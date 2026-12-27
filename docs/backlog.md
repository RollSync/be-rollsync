# Backlog

Improvements we agreed to do later. Each entry says what we have today, what to change,
and where the change goes, so whoever picks it up doesn't have to rediscover it.

## 2FA behind a feature flag

**Decision (Step 3):** 2FA stays out of everyday stock actions. Cancelling an inward, writing a
roll off and restoring it need the right permission, nothing else. Whether 2FA is needed at
all, sign-in included, goes behind a feature flag that the business switches on or off.

**Today:**
- Admins must set up 2FA before they can do anything: `stageOf` in `app/core/auth.py` sends an
  admin without 2FA to `MFA_SETUP_REQUIRED`.
- Staff and viewers may turn 2FA on for themselves (Account screen). When it's on, sign-in asks
  for the code (`MFA_PENDING`).
- Four risky actions need a fresh code (`requireStepUp`, `STEP_UP_REQUIRED`): saving settings,
  managing users, resetting someone's 2FA, and the caller's own account changes.

**To build:**
1. Add a setting `mfa_mode`, kind `choice`, with these values:
   - `off`: no 2FA anywhere. Admins aren't forced to set it up, and step-up is skipped.
   - `optional`: anyone may turn it on. Admins aren't forced to, and step-up applies only to
     users who have it on.
   - `admins` (today's behaviour, the default): admins must have it, and step-up applies.
   - `everyone`: every role must set it up at sign-in.

   It's a setting rather than an env value, so an admin can change it from the Settings screen.
   Changing it needs a step-up while the current mode asks for one.
2. Pass the mode into `StageFacts` and branch on it in `stageOf`. Read it once per request
   with the session, and cache it with the other settings if that cache exists by then.
3. Make `requireStepUp` (`app/dependencies/deps_auth.py`) let the request through when the
   mode or the user's own 2FA state means no code applies.
4. Add `GET /auth/options` (public), returning `{mfaMode}`, so the sign-in and Account screens
   show or hide the 2FA parts from the server and never hard-code them.
5. Tests:
   - Each mode against each role at sign-in.
   - Step-up skipped or required for each mode.
   - Switching from `everyone` to `off` while users are signed in (their next request uses the
     new stage).
   - The setting's audit entry.
6. Frontend:
   - The Account screen hides "Turn on 2FA" when the mode is `off`.
   - The settings catalog gets a label for `mfa_mode`.
   - The step-up dialog only opens when the server answers `STEP_UP_REQUIRED`, so it needs no
     change.

**Not in scope:** SMS or email codes. Authenticator apps only, as today.
