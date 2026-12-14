import { mount } from "svelte";
import "./styles/tokens.css";
import "./styles/base.css";
import CompanionWindow from "./windows/CompanionWindow.svelte";
import PointerWindow from "./windows/PointerWindow.svelte";
import SettingsWindow from "./windows/SettingsWindow.svelte";

// One bundle, three windows: settings opens with #settings, SPA's pointer (ADR-0071) with #pointer.
const page = location.hash === "#settings" ? SettingsWindow : location.hash === "#pointer" ? PointerWindow : CompanionWindow;
document.body.classList.toggle("transparent", page !== SettingsWindow);
mount(page, { target: document.getElementById("app")! });
