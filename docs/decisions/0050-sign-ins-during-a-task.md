# ADR-0050: Sign-ins during a task, secrets in addresses, and signed-in sites

- **Status:** Accepted
- **Date:** 2026-12-07
- **Deciders:** project owner
- **Related:** extends [ADR-0042](0042-browser-choice-and-sign-in.md) §3;
  [ADR-0040](0040-browser-use.md) §2 (steps SPA never does), [ADR-0012](0012-permission-approval-policy.md)
  (audit log), [ADR-0018](0018-memory-design.md) (secrets are never stored)

## Context

The 0.2.0 preview brought two reports about signing in through SPA's browser:

- **Google refused the sign-in during a task.** It shows "This browser or app may not be
  secure" in a window that software controls. ADR-0042 added a normal window for signing in,
  but only in Settings > Browser. During a task SPA asked the user to sign in inside its
  controlled window, which such sites refuse. SPA also noticed a sign-in only at the password
  field, and some sites ask for the email first and refuse on that step.
- **Nothing showed where SPA's browser is signed in.** The user couldn't see which sites keep a
  sign-in in SPA's profile, or sign out of one without clearing everything.

Sign-ins also bring secrets into addresses: sign-in codes and tokens come back in the address
(`?code=…`, `#access_token=…`). They reached the model, the chat and the audit log as they
were.

Hiding that the browser is automated (changing its automation flags) was ruled out: SPA does
not evade a site's checks.

## Decision

1. **A sign-in is left to the user from its first field.** The page reader marks a field whose
   `autocomplete` names an account (`username`), a passkey (`webauthn`) or a one-time code
   (`one-time-code`) as a sign-in field, as it marks password and card fields. SPA never types
   into one; the task waits for the user (ADR-0040 §2).
2. **A normal window from the task.** The waiting card offers **Sign in in a normal window**. It
   closes SPA's controlled window and opens the chosen browser as a normal program on SPA's
   profile, at the page that asked (ADR-0042 §3).
   - The core opens it only while a task waits on that sign-in step; at other times the call is
     refused.
   - When the user closes the window, the task carries on by itself. SPA's controlled window
     opens again on the page that asked, now with the sign-in.
   - **Continue** stays for sites that accept a sign-in in the controlled window.
3. **Secrets in addresses are hidden.** In the addresses SPA reports from its browser (the page,
   its tabs, a moved address), from web results and fetch errors, and in every computer-use result
   (added 2026-12-11, including scheme-less addresses such as browser address bars), the values of
   sign-in parameters are replaced with `•••`.
   - **Hidden:** `code`, `state`, `token`, `access_token`, `id_token`, `refresh_token`,
     `session`, `sig`, `key`, `auth`, `password`, `otp` and similar. Also any parameter whose
     name ends in token, signature, secret, credential or password, as signed download links
     use, and a user name and password written in the address.
   - **Where it shows:** these results are what the model, the chat, events and the audit log
     receive, so the secret reaches none of them.
   - **Not covered:** an address the model writes into a tool call is logged as written. The
     model only sees hidden values, so it cannot copy a secret from there.
   - The browser keeps the real address.
4. **Signed in on SPA's browser.** Settings > Browser lists the sites that keep cookies in SPA's
   profile for the chosen browser, with how many each has, and **Sign out** for each.
   - Only the site and the count are read, never a cookie's name or value.
   - While SPA's browser is closed, the profile's cookie store is read from a copy. While it is
     open, the browser itself is asked.
   - Signing out deletes that site's cookies. It is refused while a task uses the browser or
     the sign-in window is open, and it is written to the audit log.

## Consequences

- Sites that refuse automated sign-in can still be signed in to in the middle of a task, and the
  task goes on afterwards.
- SPA no longer types an email or a code into a sign-in form. The user does the whole sign-in.
- A site may still refuse automated use after the sign-in. SPA says so, as ADR-0042 already
  does.
- **Revisit triggers:**
  - a sign-in form that marks none of its fields (then a name-based check like the one for
    passwords);
  - a browser whose cookie store moves or changes shape.
