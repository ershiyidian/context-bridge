type RpcRequest = {
  id: number;
  jsonrpc: "2.0";
  method: string;
  params: Record<string, unknown>;
};

const DEFAULT_PORT = 8765;
const NATIVE_HOST = "com.context_bridge.native_host";

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  handleMessage(message).then(sendResponse).catch((error) => {
    sendResponse({ ok: false, error: String(error) });
  });
  return true;
});

async function handleMessage(message: any) {
  if (!message || typeof message.method !== "string") {
    throw new Error("invalid message");
  }
  const settings = await chrome.storage.local.get(["root", "tokenDigest", "port", "transport"]);
  const request: RpcRequest = {
    id: Date.now(),
    jsonrpc: "2.0",
    method: message.method,
    params: { root: settings.root || ".", ...(message.params || {}) }
  };

  if (settings.transport !== "http") {
    try {
      return await callNative(request);
    } catch (error) {
      if (settings.transport === "native") {
        throw error;
      }
    }
  }
  return callLoopbackHttp(request, settings);
}

function callNative(request: RpcRequest): Promise<unknown> {
  return new Promise((resolve, reject) => {
    const port = chrome.runtime.connectNative(NATIVE_HOST);
    let settled = false;
    port.onMessage.addListener((response) => {
      settled = true;
      port.disconnect();
      resolve(response);
    });
    port.onDisconnect.addListener(() => {
      if (!settled) {
        reject(new Error(chrome.runtime.lastError?.message || "native host disconnected"));
      }
    });
    port.postMessage(request);
  });
}

async function callLoopbackHttp(request: RpcRequest, settings: Record<string, any>) {
  const tokenDigest = settings.tokenDigest;
  if (!tokenDigest) {
    throw new Error("pair Context Bridge first with `context-bridge ext pair`");
  }
  const response = await fetch(`http://127.0.0.1:${settings.port || DEFAULT_PORT}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Context-Bridge-Token": tokenDigest
    },
    body: JSON.stringify(request)
  });
  if (!response.ok) {
    throw new Error(`bridge returned ${response.status}`);
  }
  return response.json();
}
