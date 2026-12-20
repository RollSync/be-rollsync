# Auth, users and roles: what we take from be-auth and be-users

Read-only review of `fyscal/be-auth` (login, password, OTP, sessions, OAuth, API keys) and `fyscal/be-users` (roles, permissions, hierarchy), which be-auth gets roles from (re-checked after the pull at `9131a59`, 2026-12-20). Ideas only, no code copied. For review before we build.

## 1. APIs in scope (system design §10)

- **Auth:** `POST /auth/login` · `POST /auth/logout` · `GET /auth/me` · `POST /auth/change-password`
- **2FA:** `POST /auth/2fa/setup` · `/enable` · `/verify` · `/step-up` · `/recovery-codes` · `POST /users/{id}/2fa/reset`
- **Users (admin):** `GET, POST /users` · `PATCH /users/{id}` · `POST /users/{id}/reset-password` · `POST /users/{id}/unlock`
- **Setup:** `python -m app.cli create-admin` (no default accounts)

## 2. Take and adapt

| # | Idea (where it comes from) | How we use it |
|---|---|---|
| 1 | Two separate limits: wrong guesses vs. all attempts (be-auth password service) | Lock after 5 wrong passwords per **account + IP** (stored in the database), plus 10 login tries a minute per IP (in memory) |
| 2 | Password reset ends all of the user's sessions (be-auth `ResetPassword`) | Change password, admin reset and deactivate all revoke sessions **in the same transaction** as the change. Your own change keeps only the current session, with a new token. |
| 3 | Refresh issues a new session, then revokes the old one (be-auth `RefreshSession`) | New session token at login and again when the 2FA code is accepted (stops session fixation). Insert and revoke happen in **one transaction**, not "revoke later, failure ignored". |
| 4 | Sessions table with IP, user agent and last-active time (be-auth `oauth_sessions`) | Already in our `sessions` table. Use it for "your signed-in devices" (see §3). |
| 5 | Audit records logout and refresh under the user who owns the session (be-auth commit 69957ad) | Logout and session revoke record the session's owner. A failed login records the attempted email (never the password). |
| 6 | Shows how many attempts are left; blocking time after too many (be-auth OTP) | 2FA screen shows tries left out of 5; 5 wrong codes end the half-signed-in session |
| 7 | One-time codes tied to a flow and marked used once (be-auth OTP `stateId`, `status`) | TOTP: save `last_used_step` with an atomic `UPDATE … WHERE last_used_step < :step`. Recovery code: `UPDATE … WHERE used_at IS NULL RETURNING`. |
| 8 | Old and new values kept on user changes (be-users `user_audit`) | `audit_log.changes`: role, active and email as `{old, new}`. Never password hashes, tokens or 2FA secrets. |
| 9 | User's roles resolved into a permission list (be-users `GetUserRolesAndPermissions`) | `GET /auth/me` returns `permissions[]`, so the frontend shows or hides buttons by permission, never by role name |
| 10 | Permissions grouped into categories for the admin screen (be-users `perm_category`) | Group our fixed `Permission` enum by area in code, for a read-only role table on the Users screen |
| 11 | Roles are marked inactive instead of deleted (be-users role `status`) | Users are **never deleted**, only made inactive (audit rows point to them) |
| 12 | Lock the user row, and roles in id order, **before** checking; count again after the lock (be-users `lockUserForManagement`, `checkRoleAssignmentCapacity`) | Every user change starts with `SELECT … FOR UPDATE` on the user. Demote or deactivate also locks all active admins first, so two admins demoting each other can't leave zero admins. |
| 13 | "What will change" preview before a role change (be-users update-role context endpoints) | No new API: the confirm dialog compares the old and new role's permissions from `GET /roles` ("Ravi loses: dispatch, holds…") |
| 14 | Status change done by the acting user, recorded with their id (be-users `UpdateUserStatus(actorUserID, …)`) | Every user change takes the acting admin from the session, never from the request body |

## 3. New APIs (accepted 2026-12-20, in system design §10)

- `GET /auth/sessions`: my signed-in devices (device, IP, last seen, "this device")
- `POST /auth/sessions/{id}/revoke` and `POST /auth/sessions/revoke-others`: sign out a lost warehouse phone
- `GET /roles`: the fixed role → permission table, grouped by area, for the Users screen

## 4. Gaps in our own design (decided 2026-12-20, now in system design §9, §11, §13 and schema.sql)

- **Lockout per account + IP:** §11 says "same account and IP", but `users.failed_logins` / `locked_until` lock the **whole account**, so anyone on the internet can lock out an admin. Fix with a small `login_failures (email, ip, failures, locked_until)` table.
- **"Scan session" idle limit (30 min):** nothing in `sessions` marks a session as used for scanning. Add `sessions.scanned_at`, set on the first scan.
- **"Admin signs in from a new device" email:** "new device" isn't defined. Proposal: no earlier session for this user with the same user agent and IP range in the last 90 days.
- **Admin without 2FA yet** (the first admin from `create-admin`, or a user just promoted to admin): `mfa_state` has no "must set up" value. Rule: their session can reach only `/auth/2fa/setup`, `/enable` and `/logout` until 2FA is on.
- **`must_change_password` session:** it can reach only `change-password`, `me` and `logout`.
- **Password history:** we have no history table. Take only "the new password can't be the current one" (one bcrypt check). Keeping the last N hashes costs N bcrypt checks for little benefit.

## 5. Edge cases the code must handle

- **The last active admin can't be deactivated or demoted** (`CONFLICT`), checked **after** locking the active admin rows (two parallel demotions can't both pass); an admin can't deactivate or demote themselves.
- **Role or active changes apply on the next request:** permissions are read from `users` on every request, never cached in the session.
- **Unknown email:** run a dummy bcrypt check and return the same error message as a wrong password (no account discovery from timing or wording).
- **Email:** trimmed, compared without case (`lower(email)` unique index already).
- **Passwords:**
  - at least 10 characters; spaces and Unicode allowed;
  - longer than 72 bytes is **rejected, not cut** (`checkPasswordRules` already does this).
- **Half-signed-in (2FA pending) session:** expires after 5 minutes; reaches only the code screen.
- **Step-up:** valid for 15 minutes after `mfa_verified_at`. The retried action keeps the same `clientRequestId`, so it runs only once.
- **Recovery codes:** making new ones revokes all unused old ones.
- **`last_seen_at`:** write it at most once a minute per session. A scanner sends 10 requests a second, and be-auth writes on every request.
- **Idle limits:** 12 hours idle, 7 days in total, 30 minutes idle for scan sessions. Checked on **every** request (be-auth only checks the total).
- **Client IP:** taken from Caddy's `X-Forwarded-For` (on-prem behind Cloudflare: `CF-Connecting-IP`). The whole warehouse shares one public IP, so 10 logins a minute must not block a morning shift.
- **Logs:** a structlog step blanks out `password`, `token`, `code`, `secret` and `cookie` keys before anything is written.
- **Audited events:** login success, lockout, unlock, password change or reset, role/active/email change, 2FA enable, reset or turned off, recovery codes made, session revoked.

## 6. Do NOT take (flaws found)

- Passwords hashed with **plain SHA-256 + user id** (fast, easy to brute-force). We keep bcrypt.
- **Plain-text passwords and OTP ciphertext written to logs** on failure.
- Password and OTP compared with `==` (not constant time); OTPs kept **encrypted (reversible) instead of hashed**.
- **Rate limiter reads then writes Redis** (two parallel requests both pass), and lets everything through when Redis fails.
- **Lockout counted per user only** (anyone can lock a user out) and kept in Redis (a flush resets it).
- **Session tied to the user agent:** a browser update signs everyone out, and an attacker can copy it anyway.
- **No idle timeout check;** cached session stays valid until its cache entry is deleted.
- **Old session revoke "non-fatal"** after the new one is issued (two live sessions).
- **RSA-encrypting the password in the browser** on top of HTTPS (extra keys, no real gain).
- **Password complexity classes and a regex of allowed characters** (NIST: length, not composition; spaces and Unicode allowed).
- **First password not saved to history,** so it can be reused once.
- **Hard-coded fallback client** `smart_app_backoffice` (a TODO in production code).
- **Hidden roles** (`roles.type = internal:hide`) and users the client's admin can't see or manage: no hidden or vendor-only accounts in a system the client owns. If we need support access, it's a normal admin account the client can see and deactivate.
- **Role seat limits** (`roles.max_users`): a licensing feature, not needed for one client.
- **be-users:**
  - no foreign keys;
  - permission ids stored as CSV text;
  - `parent_user_id DEFAULT 0` instead of NULL;
  - `TIMESTAMP` without time zone;
  - `DeleteRole` leaves `user_roles` rows pointing at nothing;
  - no unique `(user_id, role_id)`.

## 7. Not now (only if the client needs it later)

- **Roles and permissions stored in tables, editable at run time:** our three roles are fixed in code, and changing one is a reviewed code change.
- **Hierarchy templates (ancestor/descendant table, "my team"):** one warehouse with about 10 users has no tree. If more branches come, scope by warehouse instead.
- **API keys (key prefix + hash, per-key rate limit):** the pattern to use if Tally or another system ever calls our API.
- **OAuth clients, PKCE, social login, PIN, SMS/WhatsApp OTP, per-client password policy rows.**
- **Invite by email** (be-users `invited` status): the user sets their own password from a one-time link, so the admin never knows it. Worth adding once SES works; until then admin reset = a temporary password shown once + `must_change_password`.
