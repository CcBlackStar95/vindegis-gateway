import "@fontsource/ibm-plex-sans/latin-400.css";
import "@fontsource/ibm-plex-sans/latin-500.css";
import "@fontsource/ibm-plex-sans/latin-600.css";
import "@fontsource/ibm-plex-mono/latin-400.css";
import "@fontsource/ibm-plex-mono/latin-500.css";
import "@/styles/base.scss";

import { createPinia } from "pinia";
import { createApp } from "vue";

import App from "@/App.vue";
import i18n from "@/i18n";
import router from "@/router";

createApp(App).use(createPinia()).use(router).use(i18n).mount("#app");
