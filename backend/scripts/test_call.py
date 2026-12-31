"""Ring one booking from the command line, through the server that is already running.

    python scripts/test_call.py                  list bookings you can call
    python scripts/test_call.py apt_123          call that booking

The server applies every rule, including: outside production, only ALLOWED_TEST_NUMBERS.
It uses the development login, so it only works with SIGN_IN=dev on this machine.
"""

import sys

import httpx2

API = "http://localhost:8000"
SECTORS = ("hospital", "dental", "lab", "salon", "vehicle", "home")


def main(arguments: list[str]) -> int:
    with httpx2.Client(base_url=API, timeout=30) as client:
        login = client.post(
            "/auth/dev-login", json={"email": "test-call@example.com", "role": "staff"}
        )
        if login.status_code != 200:
            print("The development login is not available on this server.")
            return 1
        client.headers["Authorization"] = f"Bearer {login.json()['token']}"
        if not arguments:
            for sector in SECTORS:
                for item in client.get("/appointments", params={"sector": sector}).json():
                    if item["status"] != "cancelled":
                        print(item["id"], sector, item["name"], item["start_utc"])
            return 0
        reply = client.post("/calls", json={"appointment_id": arguments[0]})
        if reply.status_code != 201:
            print("Not called:", reply.json().get("detail"))
            return 1
        real = not client.get("/calls/desk").json()["simulated"]
        print("Ringing." if real else "Simulated call started: continue in the Call desk.")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
