# Install and use SPA Preview on Windows

SPA, short for Small Personal Agent, is a desktop companion that runs an AI model on your computer. It can answer questions, help draft text and work with files or apps through the tools you enable.

## 1. Check your PC

- Use a **64-bit Windows 11 PC with an Intel or AMD processor** for this preview. Check **Settings → System → About → System type**.
- Start with at least **8 GB of RAM** and **5 GB of free disk space** for the app and one of the starter models. A dedicated graphics card is optional. The preview bundles a CPU version of llama.cpp.
- Use a network connection for the initial model download, or have a compatible **GGUF** model file ready. Qwen 3.5 2B requires about **1.28 GB** to download. Gemma 4 E2B requires about **2.84 GB**.
- The preview installer includes Python, llama.cpp, its desktop C++ runtime files and cua-driver, which lets SPA work in app windows. You can install without developer tools or a separate runtime download. SPA's windows use Microsoft Edge WebView2, which Windows 11 already has; on a PC without it, setup downloads it once.

## 2. Install the app

1. Save **SPA Preview** setup from the person who shared it with you. This is an unsigned preview. Windows may show an unknown-publisher warning or block it under its security policy. If it is blocked, stop and ask the sender for a signed build. [Microsoft guidance on SmartScreen](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation)
2. Open the setup file. On the welcome screen select **Next**. Keep the suggested install folder unless you have a reason to change it.
3. Continue from the location screen and wait for installation to finish.
4. When installation completes, select **Next** if setup asks. Leave **Run SPA Preview** selected and choose **Finish**. SPA starts with a short welcome (section 3). You can also launch **SPA Preview** from the Start menu. Look for the small character on the desktop.

If you previously installed the experimental **SPA** build, exit that copy before opening **SPA Preview**. Windows lists the two installers separately. They use the same SPA chat and model data for your Windows account.

## 3. The welcome

On its first start, SPA opens a short welcome. Each step can be skipped, and if you close the window, SPA picks up where you left off.

1. **Hello:** what SPA is and how it keeps your data on this PC. Select **Let's get started**.
2. **About you:** what SPA should call you, your pronouns, what you do, where you are, your languages and likes, and how it should reply. Everything is optional. SPA reads it at the start of every chat. Change it later in **Settings → About you**.
3. **Your model:** start with **Qwen 3.5 · 2B** for the smaller download, or choose another one. Read the source and download size, then select **Download and set up**. SPA shows the progress, checks the files and starts the model. You can go on while it downloads.
   - If you already have a compatible model, choose **Use existing files**, enter the full path to the `.gguf` file, leave **llama-server program** blank and select **Save changes**. For a fully offline setup, bring the GGUF file separately.
4. **You're in charge:** choose how often SPA asks. **Manual** asks before anything risky. **Auto** just does the work, but still asks before payments, deleting and running programs, and before sending your own data off the PC after reading something written by others. The step also shows the stop key, allowed folders and the activity log. You can turn on **Let me use your app windows** here too (see section 5).
5. **Ready:** a summary of what is set up. When the model is ready, select **Open my first chat**.

Later, **Settings → Getting started** shows a checklist of what is left, and **See the welcome again** replays the welcome.
## 4. Try your first task

- Double-click the character to open chat. Try “Give me three ideas for a quick lunch” or “Draft a friendly reminder about tomorrow’s meeting.” Press **Enter** to send.
- In **Manual** mode, review an approval card when SPA asks to use a tool. Use **Settings → Allowed folders** to manage where it may work. **Settings → Activity log** shows tool use and approvals.
- Use the chat controls to pause or stop a task. The global **Ctrl+Alt+Shift+K** shortcut stops the agent by default; you can change it in **Settings → Shortcuts**. Choose **Quit SPA** from the character’s right-click menu when you want it to exit.
- Ordinary local chats work offline after setup. Web tools and remote integrations require their own connection. You can revisit this walkthrough under **Settings → Getting started**.

## 5. Let SPA work in app windows (optional)

SPA can click, type and read inside other apps' windows. The program that does this,
cua-driver, comes with SPA, so there is nothing else to install.

1. Right-click the character, choose **Settings**, then **Computer use**.
2. Turn on **Use app windows** and select **Save changes**. The page shows cua-driver as
   **included with SPA**, its telemetry as **off** and the connection as **connected**.
3. Ask for something in a window that is already open, for example "In Calculator, work out
   37 × 24 with its buttons." In **Manual** mode SPA asks before each click or keystroke, for the
   current task at most.

Good to know:

- SPA reads windows as text. It looks at a screenshot only if you turn on vision under
  **Settings → Model**, and it never saves screenshots.
- Some older Windows apps ignore clicks in the background, for example their tabs and lists.
  SPA then clicks for real: that window comes forward for about a second, then your window
  gets the focus back. **Bring a window forward when needed** turns this off.
- SPA leaves password managers, sign-in and administrator prompts alone.
- The small preview models make mistakes. Watch what SPA does, and stop it with
  your stop key (**Ctrl+Alt+Shift+K** by default) if it goes the wrong way.

## 6. Let SPA use websites (optional)

SPA can open web pages, read them, click and type, in its own browser window. That window has
its own profile, so your everyday browser, its sign-ins and its history are never touched.
You choose the browser: Microsoft Edge (comes with Windows), Google Chrome or Brave, if they
are installed.

1. Right-click the character, choose **Settings**, then **Browser**.
2. Turn on **Let SPA use websites**, pick the **Browser**, and select **Save changes**.
3. Under **Sign in to a site**, type the site (for example `accounts.google.com`) and select
   **Open to sign in**. The browser opens as a normal window; sign in, then close it. SPA uses
   those sign-ins from then on. Sites you use yourself appear under **Your sites**.
4. Ask for something, for example "Open my web mail and tell me what the newest email says."

If you ask for a different browser by name ("play it on YouTube Music in Chrome"), SPA opens
the page in that browser, with your own sign-ins, and works in its window through computer use.

Good to know:

- SPA never types passwords or card details and never solves CAPTCHAs. When a page needs one,
  the chat shows **Your turn**: do that step in SPA's browser, then select **Continue**.
- In **Auto** mode SPA works without asking, but it still asks before paying, deleting or
  running programs. Once a chat has read a web page and your own data (a file, your sites, the
  clipboard), it asks before sending to a site, once per site for the task.
- **Clear browser data** on the same page deletes the sign-ins, cookies and history in SPA's
  browser.

## 7. Update SPA

From version 0.3.0, SPA checks once a day whether a newer version is out and says so in the chat. Open **Settings → About** to read what it brings and select **Install and restart**. SPA downloads the new installer, checks its signature, closes, installs it and opens again. Your settings, chats and models stay. Nothing installs until you choose it. To stop the daily check, turn off **Check for new versions** on the same page; **Check now** still works.

On 0.2.1 or older, install 0.3.0 by hand once: download the newest **SPA Preview** from the Releases page and run it over your copy (section 2). It keeps your data.

## 8. Uninstall or keep data for later

1. Quit SPA Preview from the companion menu. Open **Windows Settings → Apps → Installed apps → SPA Preview → Uninstall**. You can also open `uninstall.exe` in the install folder.
2. Choose any data to remove. By default, all three groups are kept. The models choice shows how much space it frees.

   | Choice | What it removes |
   | --- | --- |
   | Downloaded AI models and runtime | SPA-managed weights, downloaded vision files, partial downloads, runtime files and speed test results in SPA app data. |
   | Chats, saved notes and activity log | Local chat history, saved memory, audit events and inference logs. |
   | Settings, connection keys, skills and website sign-ins | Preferences, stored integration credentials, local skills, the dedicated SPA WebView profile, and SPA's own browser profile with the sign-ins and cookies of the websites you used in it. |

3. To remove all managed SPA data, choose **Select all**, then **Uninstall**. The app and its shortcuts are always removed. Model files you selected from elsewhere, Windows shared components and cua-driver's own small settings file in your user profile (where SPA keeps its telemetry turned off) stay in place. If SPA is still running, the uninstaller asks you to quit it from its tray icon first.
4. If you keep models for a future reinstall, select **Use saved model** in Getting started. SPA checks the files before loading them.

## If something stalls

- **The download fails.** Check your connection and free disk space, then retry. You can supply a compatible GGUF file if downloads are blocked on your network.
- **The model fails to start.** Open **Settings → Model**, check the model status and file path, and try restarting it. The smaller Qwen variant is the best starting point when memory is limited.
- **The app is already installed.** Quit any running copy before opening setup. The application and your saved SPA data are stored separately. Windows **Settings → Apps → Installed apps** lists **SPA Preview** for removal.
