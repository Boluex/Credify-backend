# Celebration preferences

Authenticated customers can read and edit `GET` / `PUT /api/v1/me/celebrations`.
The response has seven event choices, `onboarding_completed`, optional
`birthday_month` / `birthday_day`, and `birthday_source`. New and existing users without a preferences
row receive the same defaults: Mother's Day, Father's Day, Workers' Day, New Year,
and birthday enabled; Christmas and Eid al-Adha disabled. The PUT body includes
`events` and `onboarding_completed`. The app's skip action saves all events off
with `onboarding_completed=true`; the client can then open home. Settings can change
the choices later.

The PUT request may include `birthday_month` and `birthday_day` together.
Omitting both retains the current date; sending both as `null` clears it. The
API validates the calendar month/day, including February 29. Manual entry
stores only month/day for reminders, separate from identity verification.
`birthday_source` identifies `manual` or `kyc` dates; KYC submission and
withdrawal do not overwrite or erase a manual choice.

Preferences live in PostgreSQL, owned by the authenticated user and deleted with
the user. Only month and day are copied from an accepted synthetic KYC
submission. The birthday choice may be enabled before a date exists; no reminder
can be scheduled until a date is available. KYC withdrawal or retention purge
clears a KYC-sourced month/day. The existing verification form is a preview and
does not submit KYC, so users can enter a reminder date in celebration settings
until it is connected to the real endpoint. This data does not verify identity,
tier, or eligibility.

`GET /api/v1/me/celebrations/upcoming` returns selected events sorted by their
next local (Lagos) occurrence. Its items have `event`, ISO `date` (or `null`),
`date_status` (`rule`, `confirmed`, or `pending_confirmation`) and `today`.
Mothering Sunday follows Easter minus 21 days; Father's Day is the third Sunday
in June; Workers' Day is May 1, Christmas December 25, and New Year January 1.
February 29 birthdays wait until the next leap year. The 2027 results are
Mothering Sunday March 7 and Father's Day June 20. Sources:
[Nigeria Mothering Sunday](https://www.timeanddate.com/holidays/nigeria/mothering-sunday),
[Nigeria Father's Day](https://www.timeanddate.com/holidays/nigeria/father-day),
and [the federal Workers' Day announcement](https://fmino.gov.ng/fg-declares-friday-1st-may-2026-as-public-holiday-to-mark-2026-workers-day-celebration/).

Eid al-Adha depends on moon sighting and Nigeria's official declaration. 2027
published dates differ, so the API returns `date: null` and
`pending_confirmation` until an independently confirmed date is supplied. The
calendar function accepts a year-to-date confirmed override for a future
reviewed admin workflow; no override is configured now. A pending item must not
trigger an exact-date countdown or reminder. There is no scheduler, push
notification or admin holiday dashboard yet.

## Local persistence

`docker-compose.yml` already mounts the named volume
`credify-dev_credify_postgres` at `/var/lib/postgresql/data`. `docker compose
stop`, `start`, `up`, and `down` retain it. `docker compose down -v` deletes it;
do not use that command for normal restarts. The current local database was
observed with five users on 16 December 2026. The backend does not retain user
passwords in plaintext, so an existing account requires its original password
to log in. Reinstalling the mobile app may clear its local session, but does not
remove server users.
