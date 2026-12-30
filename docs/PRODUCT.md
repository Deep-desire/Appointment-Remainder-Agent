# Appointment Reminder Agent: Product Document

Version 3.0, 30 December 2026. Companion files: ARCHITECTURE.md (how it is built) and FILE_STRUCTURE.md (where code goes).

## 1. What it is

An AI agent that phones customers before an appointment so they can **confirm, reschedule or cancel** by speaking Hindi or English. Staff run everything from a web app.

## 2. Why

| Problem today | What the product does |
|---|---|
| Staff spend time making reminder calls | The agent calls on schedule |
| Missed appointments leave empty slots | Customers confirm, move or cancel early |
| Changes are noted by hand | Bookings and calendar update after the call |
| Questions interrupt the front desk | The agent answers from an approved knowledge base |

## 3. Scope

**In version 1:** single tenant (one client), all six sectors, outbound calls in Hindi, English and mixed speech, Google Calendar, Excel, CSV and .ics import.

**Later:** multi-tenant, Outlook Calendar, inbound calls, SMS and WhatsApp, more languages.

**Not planned for now:** self-service signup, billing, visual flow builder, sales calls.

## 4. Users

| Role | Can do |
|---|---|
| Admin | Everything, including rules, scripts, users and integrations |
| Staff | Bookings, calls, follow-ups |
| Viewer | Read only |
| Customer | No login; speaks to the agent |

## 5. How it works

1. Staff connect Google Calendar, upload a file or add a booking.
2. The product matches each booking to a phone number.
3. It plans the reminder call from the sector's rules.
4. The agent calls, checks who is speaking and states the booking.
5. The customer confirms, moves or cancels, and may ask questions.
6. The booking, calendar and dashboard update.
7. Anything unresolved goes to "Need your team".

## 6. Feature list and behaviour

### 6.1 Sign-in
Login with registered work email through Microsoft Entra ID. Role decides what is visible.

### 6.2 Dashboard
- Counts of upcoming bookings: confirmed, rescheduled, cancelled, still to reach, need your team.
- "Need your team" list with reason and a resolve action.
- Next reminder calls, with "Call now".
- Staff load and services for the next 7 days.
- Upcoming bookings table.

### 6.3 Calendar
Day (by staff member), week and month views. Switch between bookings and planned reminder calls. Add or open a booking from the calendar.

### 6.4 Appointments
Search by name, phone, email or service. Filter by status. Add, edit, cancel, mark confirmed, export to Excel. Each booking shows its activity history. Two bookings cannot take the same staff slot.

### 6.5 Import and sync
- **Google Calendar:** connect, choose a calendar, set how often to check.
- **Files:** Excel, CSV, .ics.
- **Preview before import:** flags past dates, duplicates, repeats, missing phone, unreadable date and changed time.
- **Customer list:** finds a phone number by the guest's email.

### 6.6 Call desk
Live view of calls in progress, the queue, live transcript, end call, stop queue, switch automatic calling on or off.

### 6.7 Call history
Every attempt with time, result, summary, length and transcript. Filter by result.

### 6.8 Knowledge base
- Questions and answers per sector.
- Upload Word, PDF, Excel or text documents; switch each on or off.
- Test an answer before customers hear it.
- Services with duration and preparation instructions.

### 6.9 Greetings and scripts
Nine scripts per sector and language: greeting, reminder, confirmed, reschedule offer, rescheduled, cancel question, cancelled, no answer found, closing. Insert variables such as `{name}`, `{date}` and `{slots}`. Preview, listen, upload, download, restore defaults.

### 6.10 Settings
Sectors on or off, brand colour and logo, call rules, staff names, open days, agent name, voice and speed, calendar write-back, users.

## 7. Call behaviour

| Situation | What the agent does |
|---|---|
| Confirms | Marks confirmed, reads preparation instructions |
| Wants another time | Offers two free slots, reads the choice back, saves after "yes" |
| Wants to cancel | Asks the reason, offers to keep, then cancels |
| Asks a question | Answers from the knowledge base, or records it for the team |
| Wrong number | Apologises, ends, flags the number |
| Busy or wants a person | Records a call-back task or transfers |
| Says stop calling | Blocks that phone number for all future bookings |
| Emergency (health sectors) | Gives the emergency message and alerts staff |
| Voicemail or no answer | Retries within the rules |
| Cannot understand after 3 tries | Ends politely and creates a follow-up |

## 8. Sectors and default rules

| Sector | Call before | Booking hours | Identity check |
|---|---|---|---|
| Hospital | 24 h | 9 to 18 | Always |
| Dental clinic | 24 h | 10 to 19 | Always |
| Diagnostic lab | 24 h | 7 to 17 | Always |
| Salon and spa | 4 h | 10 to 20 | Optional, on by default |
| Vehicle service | 24 h | 9 to 18 | Optional, on by default |
| Home services | 4 h | 8 to 20 | Optional, on by default |

All sectors start with calls from 10 to 19, Monday to Saturday, three tries, one hour apart. All values are editable.

## 9. Design standard

- **Colour:** purple `#4e388a`, pink `#e95a8a`, one accent per sector, as shared tokens.
- **Type:** Bricolage Grotesque headings, Inter text, Noto Sans Devanagari for Hindi. Sizes 26, 17, 15, 13 px.
- **Spacing:** 4 px steps.
- **Left navigation:** 226 px expanded, 72 px collapsed with tooltips, choice remembered, keyboard usable.
- **Responsive:** above 1080 px multi-column; 761 to 1080 px one column; 760 px and below a slide-out menu.
- **Screens:** each has loading, empty, error and success states.
- **Accessibility:** WCAG 2.2 AA; status never shown by colour alone.

## 10. Quality targets

| Measure | Target |
|---|---|
| Reply starts after customer stops, typical | under 1.0 s |
| Same, 95th percentile | under 1.8 s |
| Agent stops when interrupted | under 300 ms |
| Booking changed without a clear "yes" | never |
| Opted-out number called again | never |

## 11. Build order

| Step | Build | Done when |
|---|---|---|
| 1 | Accounts, repository, infrastructure; start Indian number registration | Empty services deploy |
| 2 | First Hindi and English test call on Twilio | Confirm works; delay and noise measured |
| 3 | Same call on a Plivo number | Compared with Twilio |
| 4 | Call flow, tools, slot locks | Reschedule and cancel pass tests |
| 5 | API, data, login | Bookings managed through the API |
| 6 | Scheduler and dispatcher | Calls go out without clicks |
| 7 | Web app | All screens on live data |
| 8 | Six sectors, Hindi scripts, knowledge base | Each sector passes call tests |
| 9 | Google Calendar and file import | Changes appear in the calendar |
| 10 | Pilot | Targets met with real users |

## 12. Still to decide

1. Expected calls per day.
2. Record calls, and how long to keep transcripts.
3. Is Plivo acceptable, or does the client already use Exotel?
4. Target date and team size.

