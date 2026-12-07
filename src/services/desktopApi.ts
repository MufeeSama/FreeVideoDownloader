/**
 * pywebview IPC 桥接层：window.pywebview.api（Python js_api）+
 * CustomEvent 事件推送。
 */

import {
  AppSettings,
  DownloadProgressPayload,
  DownloadTaskRecord,
  StartDownloadParams,
  VideoParseResult,
} from "../types";

type PyApi = Record<string, (...args: any[]) => Promise<any>> & {
  [key: string]: any;
};

/** 等待 pywebview 注入完成（首次加载时 api 可能尚未挂载或只是空对象） */
async function waitForApi(timeoutMs = 10000): Promise<PyApi> {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const api = (window as any).pywebview?.api;
    if (api && typeof api.get_download_history === "function") {
      return api as PyApi;
    }
    await new Promise((resolve) => setTimeout(resolve, 50));
  }
  throw new Error("pywebview API 初始化超时");
}

export const desktopApi = {
  async parseVideo(rawInput: string): Promise<VideoParseResult> {
    const api = await waitForApi();
    return (await api.parse_video(rawInput)) as VideoParseResult;
  },

  async getVideoProxyUrl(url: string, platform: string = "douyin"): Promise<string> {
    try {
      const api = await waitForApi();
      const result = await api.get_video_proxy_url(url, platform);
      return typeof result === "string" && result ? result : url;
    } catch {
      return url;
    }
  },

  async startDownload(params: StartDownloadParams): Promise<DownloadTaskRecord> {
    const api = await waitForApi();
    return (await api.start_download(params)) as DownloadTaskRecord;
  },

  async cancelDownload(taskId: string): Promise<void> {
    const api = await waitForApi();
    await api.cancel_download(taskId);
  },

  async getHistory(): Promise<DownloadTaskRecord[]> {
    const api = await waitForApi();
    return (await api.get_download_history()) as DownloadTaskRecord[];
  },

  async clearHistory(): Promise<void> {
    const api = await waitForApi();
    await api.clear_download_history();
  },

  async getSettings(): Promise<AppSettings> {
    const api = await waitForApi();
    return (await api.get_app_settings()) as AppSettings;
  },

  async saveSettings(settings: AppSettings): Promise<void> {
    const api = await waitForApi();
    await api.save_app_settings(settings);
  },

  async openInExplorer(filePath: string): Promise<void> {
    const api = await waitForApi();
    await api.open_in_explorer(filePath);
  },

  async openFolder(folderPath: string): Promise<void> {
    const api = await waitForApi();
    await api.open_folder(folderPath);
  },

  async getSuggestedSavePath(
    title: string,
    author?: string,
    quality?: string,
    mediaType: string = "video"
  ): Promise<string> {
    const api = await waitForApi();
    return (await api.get_suggested_save_path(title, author, quality, mediaType)) as string;
  },

  async selectDirectory(defaultPath?: string): Promise<string | null> {
    try {
      const api = await waitForApi();
      const result = await api.select_directory(defaultPath);
      return typeof result === "string" ? result : null;
    } catch (e) {
      console.error("Failed to open directory dialog:", e);
      return null;
    }
  },

  // ---------- 剪贴板（走 Python 桥，避免浏览器权限问题） ----------
  async clipboardRead(): Promise<string> {
    const api = await waitForApi();
    return (await api.clipboard_read()) as string;
  },

  async clipboardWrite(text: string): Promise<void> {
    const api = await waitForApi();
    await api.clipboard_write(text);
  },

  // ---------- 窗口控制 ----------
  async windowMinimize(): Promise<void> {
    const api = await waitForApi();
    await api.window_minimize();
  },

  async windowToggleMaximize(): Promise<void> {
    const api = await waitForApi();
    await api.window_toggle_maximize();
  },

  async windowClose(): Promise<void> {
    const api = await waitForApi();
    await api.window_close();
  },

  // ---------- 事件监听（Python CustomEvent 推送） ----------
  async onDownloadProgress(
    callback: (payload: DownloadProgressPayload) => void
  ): Promise<() => void> {
    const handler = (event: Event) => {
      callback((event as CustomEvent<DownloadProgressPayload>).detail);
    };
    window.addEventListener("download://progress", handler);
    return () => window.removeEventListener("download://progress", handler);
  },

  async onDownloadCompleted(
    callback: (data: { task_id: string; save_path: string }) => void
  ): Promise<() => void> {
    const handler = (event: Event) => {
      callback((event as CustomEvent<{ task_id: string; save_path: string }>).detail);
    };
    window.addEventListener("download://completed", handler);
    return () => window.removeEventListener("download://completed", handler);
  },

  async onDownloadFailed(
    callback: (data: { task_id: string; error: string }) => void
  ): Promise<() => void> {
    const handler = (event: Event) => {
      callback((event as CustomEvent<{ task_id: string; error: string }>).detail);
    };
    window.addEventListener("download://failed", handler);
    return () => window.removeEventListener("download://failed", handler);
  },

  async windowConfirmExit(): Promise<void> {
    const api = await waitForApi();
    await api.window_confirm_exit();
  },
};
