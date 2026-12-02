import { mount } from "svelte";
import "./styles/tokens.css";
import "./styles/base.css";
import CompanionWindow from "./windows/CompanionWindow.svelte";
import SettingsWindow from "./windows/SettingsWindow.svelte";

// One bundle, two windows: the settings window opens with #settings.
const isSettings = location.hash === "#settings";
document.body.classList.toggle("transparent", !isSettings);
mount(isSettings ? SettingsWindow : CompanionWindow, { target: document.getElementById("app")! });
