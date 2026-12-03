# Install and use SPA Preview on Windows

SPA, short for Small Personal Agent, is a desktop companion that runs an AI model on your computer. It can answer questions, help draft text and work with files or apps through the tools you enable.

## 1. Check your PC

- Use a **64-bit Windows 11 PC with an Intel or AMD processor** for this preview. Check **Settings → System → About → System type**.
- Start with at least **8 GB of RAM** and **5 GB of free disk space** for the app and one of the starter models. A dedicated graphics card is optional. The preview bundles a CPU version of llama.cpp.
- Use a network connection for the initial model download, or have a compatible **GGUF** model file ready. Qwen 3.5 2B requires about **1.28 GB** to download. Gemma 4 E2B requires about **2.84 GB**.
- The preview installer includes Python, llama.cpp and its desktop C++ runtime files. You can install without developer tools or a separate runtime download. SPA's windows use Microsoft Edge WebView2, which Windows 11 already has; on a PC without it, setup downloads it once.

## 2. Install the app

1. Save **SPA Preview** setup from the person who shared it with you. This is an unsigned preview. Windows may show an unknown-publisher warning or block it under its security policy. If it is blocked, stop and ask the sender for a signed build. [Microsoft guidance on SmartScreen](https://learn.microsoft.com/windows/apps/package-and-deploy/smartscreen-reputation)
2. Open the setup file. On the welcome screen select **Next**. Keep the suggested install folder unless you have a reason to change it.
3. Continue from the location screen and wait for installation to finish.
4. When installation completes, select **Next** if setup asks. Leave **Run SPA Preview** selected and choose **Finish**. You can also launch **SPA Preview** from the Start menu. Look for the small character on the desktop.

If you previously installed the experimental **SPA** build, exit that copy before opening **SPA Preview**. Windows lists the two installers separately. They use the same SPA chat and model data for your Windows account.

## 3. Set up the local model

1. On first launch, SPA opens **Settings → Getting started**. If you close it, right-click the character, choose **Settings**, and select **Getting started**.
2. Start with **Qwen 3.5 · 2B** for the smaller download. You can also choose **Gemma 4 · E2B**. Read the source and download size, then select **Download and set up**. SPA shows download progress, verifies the files, and starts the model. Use **Pause download** and **Resume setup** to continue later. With a saved starter model, choose **Use saved model** and SPA verifies it before starting.
3. If you already have a compatible model, choose **Use existing files**. Enter the full path to the `.gguf` file and leave **llama-server program** blank to use the bundled copy. Select **Save changes**. For a fully offline setup, bring the GGUF file separately.
4. Wait for **Your model is ready**. Choose **Open chat with this example**. The example appears in the chat box for you to edit or send.

## 4. Try your first task

- Double-click the character to open chat. Try “Give me three ideas for a quick lunch” or “Draft a friendly reminder about tomorrow’s meeting.” Press **Enter** to send.
- In **Manual** mode, review an approval card when SPA asks to use a tool. Use **Settings → Allowed folders** to manage where it may work. **Settings → Activity log** shows tool use and approvals.
- Use the chat controls to pause or stop a task. The global **Ctrl+Alt+Shift+K** shortcut stops the agent. Choose **Quit SPA** from the character’s right-click menu when you want it to exit.
- Ordinary local chats work offline after setup. Web tools and remote integrations require their own connection. You can revisit this walkthrough under **Settings → Getting started**.

## 5. Uninstall or keep data for later

1. Quit SPA Preview from the companion menu. Open **Windows Settings → Apps → Installed apps → SPA Preview → Uninstall**. You can also open `uninstall.exe` in the install folder.
2. Choose any data to remove. By default, all three groups are kept. The models choice shows how much space it frees.

   | Choice | What it removes |
   | --- | --- |
   | Downloaded AI models and runtime | SPA-managed weights, downloaded vision files, partial downloads and runtime files in SPA app data. |
   | Chats, saved notes and activity log | Local chat history, saved memory, audit events and inference logs. |
   | Settings, connection keys and skills | Preferences, stored integration credentials, local skills and the dedicated SPA WebView profile. |

3. To remove all managed SPA data, choose **Select all**, then **Uninstall**. The app and its shortcuts are always removed. Model files you selected from elsewhere and Windows shared components stay in place. If SPA is still running, the uninstaller asks you to quit it from its tray icon first.
4. If you keep models for a future reinstall, select **Use saved model** in Getting started. SPA checks the files before loading them.

## If something stalls

- **The download fails.** Check your connection and free disk space, then retry. You can supply a compatible GGUF file if downloads are blocked on your network.
- **The model fails to start.** Open **Settings → Model**, check the model status and file path, and try restarting it. The smaller Qwen variant is the best starting point when memory is limited.
- **The app is already installed.** Quit any running copy before opening setup. The application and your saved SPA data are stored separately. Windows **Settings → Apps → Installed apps** lists **SPA Preview** for removal.
