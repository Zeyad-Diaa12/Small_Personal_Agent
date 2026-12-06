# Security policy

SPA acts on a real computer: it reads and changes files, drives app windows and a browser, and
can send data to the sites, apps and services the user allows. A security bug here can reach a
person's own data, so reports are very welcome.

## Supported versions

SPA is a developer preview. Fixes go into the next preview and `main`; older previews are not
patched.

| Version | Supported |
|---|---|
| The latest preview on the [Releases page](https://github.com/Zeyad-Diaa12/Small_Personal_Agent/releases) | ✅ |
| `main` | ✅ |
| Older previews | ❌ |

## Report a vulnerability

Do **not** report security problems in a public issue, discussion or pull request.

Use GitHub's [private vulnerability reporting](https://github.com/Zeyad-Diaa12/Small_Personal_Agent/security/advisories/new).
Only the maintainers can see the report. Include:

- what is affected (the SPA version, and the tool, setting or file involved);
- how to reproduce it, step by step;
- the impact you see.

Leave your own personal data out of the report. SPA is maintained by one person, so a reply may
take a few days. You will be credited when the fix ships, unless you prefer not to be.

## What counts

Examples of what SPA treats as a security bug:

- **A way around an approval:** an action that should ask (deleting, paying, running code,
  sending data off the computer after the chat read outside text) runs without asking.
- **Prompt injection that leads to action:** text in a web page, file, window or tool result
  makes SPA do something the user did not ask for.
- **Data leaving the device unexpectedly:** chats, files, memory or About you values sent
  anywhere the user did not choose.
- **Secrets exposed:** an API key, token or OAuth credential written to `config.json`, chats,
  the audit log, error messages or anything else outside SPA's encrypted secret store.
- **The core's connection:** the local WebSocket accepting a caller without its token, from
  another origin, or from another computer.
- **SPA's own data reached by the model:** settings, chats, memory or the audit log read or
  written through a tool.
- **Release integrity:** an installer that does not match its published SHA-256 checksum, or a
  build step that runs code it did not pin.

Not security bugs on their own, but welcome as normal issues:

- the model gives a wrong or unhelpful answer, with no safety effect;
- something that already needs administrator rights or full control of the user's account.

The design behind these rules is in the decision records, starting with
[ADR-0012 (permission policy)](docs/decisions/0012-permission-approval-policy.md) and
[ADR-0013 (core and companion connection)](docs/decisions/0013-agent-event-contract.md).
