import type { ManifestV3Export } from "@crxjs/vite-plugin";

const manifest: ManifestV3Export = {
  manifest_version: 3,
  name: "Context Bridge Companion",
  version: "0.2.0",
  description: "Attach local Context Bridge bundles and apply SemPatch replies from web LLMs.",
  permissions: ["storage", "activeTab", "scripting", "nativeMessaging"],
  host_permissions: [
    "https://chat.openai.com/*",
    "https://chatgpt.com/*",
    "https://claude.ai/*",
    "https://gemini.google.com/*",
    "https://poe.com/*"
  ],
  background: {
    service_worker: "src/background.ts",
    type: "module"
  },
  content_scripts: [
    {
      matches: [
        "https://chat.openai.com/*",
        "https://chatgpt.com/*",
        "https://claude.ai/*",
        "https://gemini.google.com/*",
        "https://poe.com/*"
      ],
      js: ["src/content_script.ts"]
    }
  ],
  action: {
    default_title: "Context Bridge"
  }
};

export default manifest;
