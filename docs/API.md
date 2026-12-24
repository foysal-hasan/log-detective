# API of Log detective

Create a key on the account page and send it as `Authorization: Bearer <key>`. Errors have a `code` and a `message` that can be shown to people. A running service describes every field at `/docs`.

| Status | Meaning |
|---|---|
| 202 | Accepted; the result follows in the background |
| 401, 403 | Not signed in, or not allowed |
| 402 | A limit of the plan is reached |
| 404 | Not found, also for things of other customers |
| 409 | Somebody else changed it first |
| 422 | The input cannot be used; the message says why |
| 429 | Too many requests; `Retry-After` says how long to wait |

## Log detective

| Route | What it does |
|---|---|
| `POST /api/v1/log-detective/investigations` | The analysis runs in the background. Read the investigation until its status is no longer `analysing`. Passwords, keys and tokens that are recognized are removed before the log is saved. |
| `GET /api/v1/log-detective/investigations` | Your organization's investigations, newest first, without the analysis. |
| `POST /api/v1/log-detective/investigations/files` | One text file of up to 5 MB: ISO-timestamped text, syslog, web access logs or JSON lines. |
| `POST /api/v1/log-detective/investigations/example` | The log of an invented incident, to try the product with. |
| `GET /api/v1/log-detective/investigations/{investigation_id}` | One investigation with its timeline, findings, kinds of message, AI hypotheses and notes. |
| `DELETE /api/v1/log-detective/investigations/{investigation_id}` | Deletes the investigation with its log, hypotheses and notes. |
| `GET /api/v1/log-detective/investigations/{investigation_id}/lines` | Lines of the saved log, without the secrets that were removed. Lines are cut at 4,000 characters. |
| `POST /api/v1/log-detective/investigations/{investigation_id}/hypotheses` | Sends up to 220 lines to the AI. Read the investigation until `ai_status` is no longer `working`. |
| `PUT /api/v1/log-detective/investigations/{investigation_id}/notes` | Replaces the team's notes. 409 when somebody saved others since the revision you send. |

## Sign in

| Route | What it does |
|---|---|
| `POST /api/v1/auth/register` | Create an account and an organization. Always answers the same, also when the address is known. |
| `POST /api/v1/auth/verify` | Confirm an email address with the token from the message. |
| `POST /api/v1/auth/login` | Sign in and get the session cookie. |
| `POST /api/v1/auth/logout` | End this session. |
| `POST /api/v1/auth/request-reset` | Send a link for a new password, if the account exists. |
| `POST /api/v1/auth/reset` | Choose a new password with the token from the message. Ends every session. |
| `POST /api/v1/auth/accept-invitation` | Join an organization with the token from the invitation. |

## Account

| Route | What it does |
|---|---|
| `GET /api/v1/account/me` | Who is signed in, and for which organization. |
| `GET /api/v1/account/members` | The people in your organization. |
| `POST /api/v1/account/invitations` | Invite somebody by email. Needs the admin role. |
| `DELETE /api/v1/account/members/{user_id}` | Remove somebody from your organization. Needs the admin role. |
| `GET /api/v1/account/api-keys` | Your organization's API keys, without the keys themselves. |
| `POST /api/v1/account/api-keys` | Create a key for your own programs. It is shown only once. |
| `DELETE /api/v1/account/api-keys/{key_id}` | Make a key useless at once. |
| `GET /api/v1/account/ai-usage` | AI cost of your organization this month, and its limit. |
| `GET /api/v1/account/history` | The latest 100 changes to members, keys and plan. |
| `GET /api/v1/products` | The products of this service. |
