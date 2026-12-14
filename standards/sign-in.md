# Sign-in standard — one way in, for every app we build

Every one of our apps signs people in the same way. Plan, build and judge a
sign-in card to the six rules below, in this order; do not re-argue them on
the card. Where an app cannot yet hold a rule, it is named under "Known
departures", never hidden.

## The rules

1. **One sign-in page, Keel's.** Every product signs people in through the one
   Keel sign-in page. It never sends them to AWS's hosted sign-in pages, and
   it draws none of these screens itself: everything before a person is signed
   in, and every screen about their password or second step, is Keel's. It is
   one package that each product serves at its own web address, and a product
   hands Keel a short list of settings. The specification is foundry's
   `docs/specs/keel-sign-in.md` (DRE-10553). Until Keel's page and its reset
   screens are built, an app's own page and the user pool's reset pages are
   known departures, named below.

2. **Password first.** The first screen asks for the email and the password.
   "Email me a code instead" (an emailed one-time code) and "Continue with
   Google" (only where the company's Google client is set up) are the other
   ways in. A passkey signs in on that same page, tied to the product's own
   web address, never to the user pool's. "Forgot password?" leads to Keel's
   own reset screens, which the specification draws. Until Keel's reset
   screens are built, "Forgot password?" opens the user pool's own
   forgot-password page directly, never a hosted sign-in page first. AWS ends
   every reset on that page on the pool's own sign-in page:
   "After your user submits a valid reset code and new password,
   /confirmforgotPassword redirects them to /login to sign in with their new
   password"
   ([managed login endpoints](https://docs.aws.amazon.com/cognito/latest/developerguide/managed-login-endpoints.html)).
   So after a reset the person signs in once there, with the new password,
   and comes back to the app. Both screens are known departures from rule 1,
   named below.

3. **Nobody is emailed unless they ask.** A password sign-in sends no email.
   Only "Email me a code instead" and "Forgot password?" send one, and both
   are the person asking.

4. **Tokens never reach page scripts.** Tokens live only in HttpOnly cookies
   set by the app's server. No page script reads, stores or logs one.

5. **Guessing is limited per person.**
   - **One message for every failed password.** A wrong password, an unknown
     email and a password typed by a person who has none get the same
     message.
   - **`SELECT_CHALLENGE` after a password.** AWS: "If the preferred
     challenge isn't available, Amazon Cognito responds with
     `SELECT_CHALLENGE` and a list of available challenges"
     ([Manage authentication methods in AWS SDKs](https://docs.aws.amazon.com/cognito/latest/developerguide/authentication-flows-selection-sdk.html)).
     Handle it as Portico does. When the list includes `PASSWORD`, the app
     answers once with `ANSWER: "PASSWORD"` and the password, as Portico's
     live sign-in smoke check does (`signIn()` in its
     `infra/scripts/signin_smoke_lib.ts`), and reads that answer like any
     other. When the list does not include `PASSWORD` (a person with no
     password), it reads as a wrong password, with no further call, as
     Portico's page treats an answer it did not ask for (`ebOtpStarted` in
     its `client/comments.js`). Either way the app never answers
     `SELECT_CHALLENGE` with an emailed code and sends no emailed-code
     request for it (rule 3).
   - **The emailed-code button answers every email alike.** AWS: "Amazon
     Cognito responds to requests for choice-based authentication with a
     random selection from the challenge types allowed for the user pool.
     Your user pool might return a passkey, one-time password, or password
     challenge"
     ([Managing user existence error responses](https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pool-managing-errors.html)).
     So where the app's server asks for the emailed code, three user pool
     answers are excepted: the emailed-code challenge itself, the pool-wide
     request quota (`TooManyRequestsException`) and the pool being
     unreachable. Every other answer — another challenge type,
     `SELECT_CHALLENGE`, a disabled or unknown person, or a per-person
     limit — is answered exactly as a real send is: the same status, the
     same body, the same cookies, a masked address the server makes from
     the email typed, and no further call to the pool. A code typed against
     such a step reads as a wrong code until the step expires, as a wrong
     code on a real step does. A per-person limit on this step is
     deliberately indistinguishable from a send, because telling it apart
     would tell a caller the email belongs to someone; when the step expires
     the person is shown what a real step's expiry shows and may ask for a
     new code.
   - **Lockout reads as lockout, on the password step.** On the password
     step, the user pool's lockout and throttling answers read "Too many
     tries. Wait a few minutes and try again", never "wrong password". The
     emailed-code step never shows it for a per-person limit; that answer is
     masked as a send, above.
   - **The limit counts each person's own address.** Where the browser calls
     the sign-in service directly, the user pool's firewall does. Where the
     app's server makes the calls, its sign-in routes carry their own limit
     on the load balancer's firewall, live before the routes answer, and the
     server's own address is left out of the user pool's limit.

6. **A person with no password signs in with an emailed code. Whether
   "Forgot password?" can give them one depends on how the app made them,
   and this standard says only what AWS says.** An invited newcomer has no
   password and uses "Email me a code instead". A pool answer that the person
   must set or reset a password reads "Email yourself a code to sign in".
   "Forgot password?" is on every first screen. AWS says three things about
   who it serves:
   - A person made with no temporary password, in a pool that allows the
     emailed code as a first step, "immediately go\[es\] into a `CONFIRMED`
     state"
     ([Creating user accounts as administrator, "Create users without passwords"](https://docs.aws.amazon.com/cognito/latest/developerguide/how-to-create-user-accounts.html)).
   - A person in `FORCE_CHANGE_PASSWORD`, made with a temporary password,
     "can't use the ForgotPassword API call and doesn't receive the
     verification code"
     ([AWS knowledge center](https://repost.aws/knowledge-center/cognito-forgot-password)).
   - A reset code goes only to a verified email address or phone number
     ([ForgotPassword](https://docs.aws.amazon.com/cognito-user-identity-pools/latest/APIReference/API_ForgotPassword.html)).

   So each app's plan reads how it makes its people and states which of these
   they are. An app whose people end up in `FORCE_CHANGE_PASSWORD`, or
   without a verified email address, says plainly that they sign in by an
   emailed code they ask for and cannot set a password through "Forgot
   password?" until it names another way.

## Where it came from

The CEO's decision of 2026-12-12. His two signed answers, word for word:
"Login should be modeled after how we've done it for Portico. Should be
standard across all of our apps now. Make sure to make a note of that." and
"We draw our own sign-in page like Portico's, but it asks for the password
first, with an emailed code and Google as the other ways; nobody is emailed
unless they ask, and Portico later changes to match."

Amended by his decision of 2026-12-13: one sign-in for every product, kept
in Keel. His words: "We should just make one style for all of them because
we just need to repeat that pattern again and again and that should go in
Keel". Rules 1 and 2 were rewritten to it. Where the 2026-12-12 answers say
"our own sign-in page", read Keel's page, the same for every product. The
specification is foundry's `docs/specs/keel-sign-in.md` (DRE-10553), and
his decisions on what Keel builds for it are on DRE-10566.

## Who follows it

DeltaSolv is the first app built to it: its web sign-in, epic DRE-10279, with
the server's routes `/auth/sign-in/password`, `/auth/sign-in/email-code` and
`/auth/sign-in/code`. Portico changes its page to lead with the password in
the same epic. Which of rule 6's cases each app's invited people are is read
by that app's own sign-in card and stated in its pull request — DeltaSolv's
server routes card, DRE-10358, and the Portico card, DRE-10361. This standard
does not guess it. Keel's sign-in page and the server pieces it needs are
foundry's epic DRE-10566.

## Known departures

Each is named here so nobody mistakes it for the rule.

- **Rule 4, Portico.** Portico's browser keeps its refresh token in
  `localStorage`, an accepted risk in Portico's ADR-0003. Moving it to
  HttpOnly cookies is not part of DRE-10279.
- **Rule 1, DeltaSolv and Portico.** Each draws its own sign-in page today:
  Portico's is live and DeltaSolv's is epic DRE-10279. Each moves to Keel's
  page once DRE-10566 has built it.
- **Rule 2, every app.** Passkey sign-in on the page is not built. Today a
  passkey signs in only on the user pool's own pages, because it is tied to
  the pool's address. DRE-10566 builds it on Keel's page and ties each
  passkey to the product's own address. A passkey is tied to one address,
  so people then register their passkey again.
- **Rule 1, every app.** Keel's reset screens are not built. So "Forgot
  password?" opens the user pool's own forgot-password page, and after the
  reset every app shows the user pool's own sign-in page once, because AWS
  ends the reset there (rule 2). Both are replaced by Keel's reset screens,
  which the specification draws. No card builds them yet: DRE-10566 lists
  them for its plan to take or leave. Until they are built, a sign-in card links out as rule 2
  says and is not sent back for it.
- **Rule 5, Portico.** Portico's emailed-code button calls the user pool from
  the browser, so a caller sees the pool's own answer, which for an unknown
  email may be another challenge type. No page can hide that, so rule 5's
  emailed-code clause does not yet hold for Portico. Moving that call behind
  Portico's server is not part of DRE-10279.
