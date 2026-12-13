// OmniGrab browser button: hands a link to the OmniGrab app through the omnigrab:// link, which the OmniGrab
// installer registers. The browser asks once whether it may open OmniGrab. Nothing is sent anywhere else.
const PAGE_KINDS = [["og-video", "Download with OmniGrab", "video"], ["og-audio", "Save as MP3 with OmniGrab", "audio"]];

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.removeAll(() => {
    for (const [id, title] of PAGE_KINDS) {
      chrome.contextMenus.create({ id: id + "-link", title, contexts: ["link"] });
      chrome.contextMenus.create({ id: id + "-page", title, contexts: ["page", "video", "audio"] });
    }
  });
});

function ogLink(url, kind) {
  return "omnigrab://download?" + new URLSearchParams({ url, kind }).toString();
}

function send(tabId, url, kind) {
  if (!/^https?:\/\//i.test(url || "")) return;
  chrome.scripting.executeScript({
    target: { tabId },
    func: (href) => { const a = document.createElement("a"); a.href = href; a.rel = "noopener"; document.body.appendChild(a); a.click(); a.remove(); },
    args: [ogLink(url, kind)]
  });
}

chrome.contextMenus.onClicked.addListener((info, tab) => {
  const kind = String(info.menuItemId).startsWith("og-audio") ? "audio" : "video";
  const url = String(info.menuItemId).endsWith("-link") ? info.linkUrl : info.pageUrl;
  if (tab && tab.id >= 0) send(tab.id, url, kind);
});

chrome.action.onClicked.addListener((tab) => {
  if (tab && tab.id >= 0) send(tab.id, tab.url, "video");
});
