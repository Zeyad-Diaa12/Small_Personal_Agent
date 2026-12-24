# ADR-0078: Your own OAuth app and service accounts

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** project owner
- **Related:** amends [ADR-0031](0031-remote-mcp-servers-and-secrets.md) (remote servers and the secret store) and
  [ADR-0068](0068-mcp-marketplace.md) (marketplace and sign-in);
  [ADR-0075](0075-one-end-for-every-task.md) (how a task ends)

## Context

SPA signs in to a connected service by registering itself with it. Several large services do not allow that. They want a client
ID, often with a secret, from an app the user created in their own account. Google, Zoom, Slack, Box and HubSpot are examples.
Some company servers have no person to sign in at all and give out a client ID and secret for a service account.

Three things need care:

- A secret must only ever go to the sign-in server it belongs to.
- Vendors compare the return address of a sign-in exactly, and they differ in which local addresses they accept.
- The library SPA uses can send a call a second time by itself: after the server reports a changed tool description, and after a
  sign-in during the call. For a call that sends or changes something, that could do it twice.

## Options considered

### Option A: publish an identity file for SPA on the web
- Pros: one click for servers that accept it.
- Cons: it needs hosting that must never go away. The owner decided against it for now.

### Option B: the user enters their own app (chosen)
- Pros: works with every service that lets people create apps. The user keeps control over what the app may do.
- Cons: setting up an app with the vendor takes some minutes and differs per vendor.

### Option C: ship SPA's own client IDs
- Pros: one click.
- Cons: a secret inside an open-source program is not secret, and vendors review such apps.

## Decision

1. **Two more ways to connect:** *Your own app* (client ID, optional secret, permissions) and *Service account* (client ID and
   secret, no browser). A service account is only for servers the user adds by hand, and is clearly labelled.
2. **The sign-in server is fixed at setup.** SPA finds it, shows its address, and keeps it. A different one, also for the token address, is
   refused before anything secret is sent. For these two ways SPA never registers itself, and the permissions never grow without
   asking the user.
3. **One return address:** `http://127.0.0.1:43117/callback`, or the same with `localhost` where a vendor needs that. SPA always listens
   on this computer only. The user can copy the address. If the port is in use, SPA says so and stops. A vendor that accepts no
   local http address can't be connected this way.
4. **The secret is kept in the encrypted store,** apart from the sign-in. Signing out, reconnecting and changing permissions keep it.
   It goes when the server is removed or its address, client ID or sign-in server changes. SPA never shows it again, not even to its own Settings page.
5. **Permissions the user gave SPA belong to one sign-in.** A changed client, address, permission list or account ends the grants, the
   automatic trust and the running connection. A renewal that finishes after signing out or replacing the sign-in writes nothing.
6. **Every call to a connected service is sent once.** SPA renews a sign-in before the call when it knows the end is near. If the server
   refuses a call because the sign-in has ended, SPA renews it and tells the model the call was not accepted. The model may then make
   a new, visible call. If renewing fails, the task ends with its work saved and a **Sign in again** button. Nothing is repeated
   afterwards.
7. **Keys** work as before, and a server may ask for two of them.
8. **The marketplace** describes such services with data: setup page, permissions and which return address they accept. An entry is
   added only when the vendor's own documentation says it works.

## Consequences

- The large services become possible without SPA running anything on the web.
- Servers that don't say when a sign-in ends cost one extra model step when it does.
- Servers already set up keep their trust, because the new fields count only when they are used.
- **Revisit when** many vendors accept a published identity file, or if the fixed port often turns out to be in use.
