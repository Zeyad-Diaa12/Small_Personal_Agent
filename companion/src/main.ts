import { mount } from "svelte";
import "./app.css";
import Companion from "./Companion.svelte";
import Settings from "./Settings.svelte";

const isSettings = location.hash === "#settings";
document.body.classList.toggle("transparent", !isSettings);
mount(isSettings ? Settings : Companion, { target: document.getElementById("app")! });
