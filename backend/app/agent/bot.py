"""The audio side of a real call: Twilio audio in, speech out.

Pipecat turns sound into text and text into sound. What to say is decided by `Conversation`.
There is no language model in this pipeline.
"""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADParams
from pipecat.frames.frames import EndFrame, Frame, TTSSpeakFrame, TTSUpdateSettingsFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.serializers.base_serializer import FrameSerializer
from pipecat.serializers.plivo import PlivoFrameSerializer
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.cartesia.tts import (
    CartesiaTTSService,
    CartesiaTTSSettings,
    GenerationConfig,
)
from pipecat.services.deepgram.flux.tts import DeepgramFluxTTSService, DeepgramFluxTTSSettings
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.transcriptions.language import Language
from pipecat.transports.websocket.fastapi import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)
from pipecat.turns.user_start import MinWordsUserTurnStartStrategy
from pipecat.turns.user_stop import TurnAnalyzerUserTurnStopStrategy
from pipecat.turns.user_turn_strategies import UserTurnStrategies
from pipecat.workers.runner import WorkerRunner
from starlette.websockets import WebSocket

from app.core.config import Settings
from app.workers.dispatcher import CallCenter, CallRefused

logger = logging.getLogger(__name__)

SAMPLE_RATE = 8000  # telephone audio
# While the agent talks, one word ("haan", "ok") does not interrupt it.
WORDS_TO_INTERRUPT = 2

Switch = Callable[[str, float], Frame | None]


@dataclass
class Voice:
    """The speech vendors, so that tests can stand in for them."""

    stt: Callable[[], FrameProcessor]
    tts: Callable[[str, float], FrameProcessor]
    switch: Switch  # the frame that changes the voice's language mid-call
    serializer: Callable[[str, str], FrameSerializer]


def _secret(value: Any) -> str:
    return value.get_secret_value() if value else ""


def _cartesia(settings: Settings) -> tuple[Callable[[str, float], FrameProcessor], Switch]:
    def tts_settings(language: str, speed: float) -> CartesiaTTSSettings:
        hindi = language == "hi-IN"
        return CartesiaTTSSettings(
            voice=(settings.cartesia_voice_id_hi if hindi else settings.cartesia_voice_id_en) or "",
            language=Language.HI if hindi else Language.EN,
            generation_config=GenerationConfig(speed=speed),
        )

    def tts(language: str, speed: float) -> FrameProcessor:
        return CartesiaTTSService(
            api_key=_secret(settings.cartesia_api_key), settings=tts_settings(language, speed)
        )

    def switch(language: str, speed: float) -> Frame:
        return TTSUpdateSettingsFrame(delta=tts_settings(language, speed))

    return tts, switch


def _deepgram(settings: Settings) -> tuple[Callable[[str, float], FrameProcessor], Switch]:
    def tts_settings(language: str, speed: float) -> DeepgramFluxTTSSettings:
        hindi = language == "hi-IN"
        return DeepgramFluxTTSSettings(
            voice=settings.deepgram_voice_hi if hindi else settings.deepgram_voice_en,
            speed=None if speed == 1.0 else speed,
        )

    def tts(language: str, speed: float) -> FrameProcessor:
        return DeepgramFluxTTSService(
            api_key=_secret(settings.deepgram_api_key), settings=tts_settings(language, speed)
        )

    def switch(language: str, speed: float) -> Frame:
        return TTSUpdateSettingsFrame(delta=tts_settings(language, speed))

    return tts, switch


def _serializer(settings: Settings) -> Callable[[str, str], FrameSerializer]:
    if settings.phone_provider == "plivo":
        return lambda stream_sid, call_sid: PlivoFrameSerializer(
            stream_sid,
            call_id=call_sid,
            auth_id=settings.plivo_auth_id,
            auth_token=_secret(settings.plivo_auth_token),
        )
    return lambda stream_sid, call_sid: TwilioFrameSerializer(
        stream_sid,
        call_sid=call_sid,
        account_sid=settings.twilio_account_sid,
        auth_token=_secret(settings.twilio_auth_token),
    )


def vendor_voice(settings: Settings) -> Voice:
    tts, switch = (_cartesia if settings.tts_provider == "cartesia" else _deepgram)(settings)
    return Voice(
        stt=lambda: DeepgramSTTService(
            api_key=_secret(settings.deepgram_api_key),
            # "multi" follows callers who mix Hindi and English.
            settings=DeepgramSTTService.Settings(
                model="nova-3", language="multi", endpointing=100, smart_format=True
            ),
        ),
        tts=tts,
        switch=switch,
        serializer=_serializer(settings),
    )


async def reply_frames(
    center: CallCenter, call_id: str, text: str, switch: Callable[[str], Frame | None]
) -> list[Frame]:
    """What to push into the pipeline after the customer's turn."""
    try:
        call = center.get(call_id)
        before = call.conversation.language
        call, replies = await center.say(call_id, text)
    except CallRefused:
        return []
    frames: list[Frame] = []
    after = call.conversation.language
    if after != before and (change := switch(after)):
        frames.append(change)
    frames += [TTSSpeakFrame(line) for line in replies]
    if call.conversation.ended:
        frames.append(EndFrame())  # hangs up once everything before it has been spoken
    return frames


async def run_call(
    websocket: WebSocket,
    *,
    center: CallCenter,
    call_id: str,
    stream_sid: str,
    call_sid: str,
    voice: Voice,
    speed: float,
) -> None:
    conversation = center.get(call_id).conversation
    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            serializer=voice.serializer(stream_sid, call_sid),
        ),
    )
    turns = LLMContextAggregatorPair(
        LLMContext(),
        user_params=LLMUserAggregatorParams(
            vad_analyzer=SileroVADAnalyzer(params=VADParams(stop_secs=0.2)),
            user_turn_strategies=UserTurnStrategies(
                start=[MinWordsUserTurnStartStrategy(min_words=WORDS_TO_INTERRUPT)],
                stop=[TurnAnalyzerUserTurnStopStrategy(turn_analyzer=LocalSmartTurnAnalyzerV3())],
            ),
        ),
    ).user()
    worker = PipelineWorker(
        Pipeline(
            [
                transport.input(),
                voice.stt(),
                turns,
                voice.tts(conversation.language, speed),
                transport.output(),
            ]
        ),
        params=PipelineParams(audio_in_sample_rate=SAMPLE_RATE, audio_out_sample_rate=SAMPLE_RATE),
        enable_rtvi=False,
    )

    async def on_turn(aggregator: Any, strategy: Any, message: Any) -> None:
        if message.content:
            frames = await reply_frames(
                center, call_id, message.content, lambda lang: voice.switch(lang, speed)
            )
            await worker.queue_frames(frames)

    async def on_connected(connected: Any, client: Any) -> None:
        opening = [TTSSpeakFrame(line) for who, line in conversation.transcript if who == "agent"]
        await worker.queue_frames(opening)

    async def on_disconnected(connected: Any, client: Any) -> None:
        await worker.cancel()

    turns.add_event_handler("on_user_turn_stopped", on_turn)
    transport.add_event_handler("on_client_connected", on_connected)
    transport.add_event_handler("on_client_disconnected", on_disconnected)

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    try:
        await runner.run()
    finally:
        # The line dropped before the conversation finished. Shielded: the record of the call
        # must be saved even if the socket's own task is being cancelled.
        if call_id in center.live:
            await asyncio.shield(center.end(call_id))
