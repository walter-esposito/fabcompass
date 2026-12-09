import type { CapacitorConfig } from "@capacitor/cli";

const config: CapacitorConfig = {
  appId: "com.orcaforge.app",
  appName: "FabCompass",
  webDir: "dist",
  server: {
    // In dev usa il Vite dev server; in produzione usa i file statici in dist/.
    url: "http://127.0.0.1:5173",
    cleartext: true,
  },
};

export default config;
