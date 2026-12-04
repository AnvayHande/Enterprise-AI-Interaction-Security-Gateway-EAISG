// Isolated-world bridge between MAIN-world page-world.js and the MV3
// background service worker.
//
// This script can outlive the extension: reloading or updating the extension
// invalidates the old content-script context, and `chrome.runtime` then
// becomes unavailable. Every call must handle that instead of throwing a raw
// TypeError into the page's security alert.

type BridgeResponse = {
  success: boolean;
  error?: string;
  authRequired?: boolean;
  data?: unknown;
};

const CONTEXT_INVALIDATED_MESSAGE =
  'The EAISG extension was updated or reloaded. Refresh this page, then try again.';

function getRuntime(): typeof chrome.runtime | null {
  try {
    if (typeof chrome === 'undefined' || !chrome.runtime) return null;
    // An invalidated extension context has no runtime id.
    if (!chrome.runtime.id || typeof chrome.runtime.sendMessage !== 'function') {
      return null;
    }
    return chrome.runtime;
  } catch {
    return null;
  }
}

function respond(id: string, response: BridgeResponse): void {
  window.postMessage({ type: 'EAISG_CHECK_RESPONSE', id, response }, '*');
}

function friendlyErrorMessage(error: unknown): string {
  const text =
    error instanceof Error
      ? error.message
      : typeof error === 'string'
        ? error
        : '';

  if (
    text.includes('Extension context invalidated') ||
    text.includes('Cannot read properties of undefined') ||
    text.includes('TypeError')
  ) {
    return CONTEXT_INVALIDATED_MESSAGE;
  }
  return 'The EAISG extension could not reach its background service. Refresh this page, then try again.';
}

function forwardToBackground(id: string, message: unknown): void {
  const runtime = getRuntime();
  if (!runtime) {
    respond(id, { success: false, error: CONTEXT_INVALIDATED_MESSAGE });
    return;
  }

  try {
    runtime.sendMessage(message, (response) => {
      let lastError: string | undefined;
      try {
        lastError = runtime.lastError?.message;
      } catch {
        lastError = CONTEXT_INVALIDATED_MESSAGE;
      }

      if (lastError) {
        respond(id, { success: false, error: friendlyErrorMessage(lastError) });
        return;
      }
      if (response === undefined) {
        respond(id, {
          success: false,
          error:
            'The EAISG extension did not respond. Refresh this page, then try again.',
        });
        return;
      }
      respond(id, response as BridgeResponse);
    });
  } catch (error) {
    respond(id, { success: false, error: friendlyErrorMessage(error) });
  }
}

window.addEventListener('message', (event) => {
  if (event.source !== window || !event.data || typeof event.data.id !== 'string') {
    return;
  }

  if (event.data.type === 'EAISG_CHECK_PROMPT') {
    const { prompt, id, aiModel } = event.data;
    forwardToBackground(id, {
      type: 'ANALYZE_PROMPT',
      payload: { prompt, aiModel },
    });
  } else if (event.data.type === 'EAISG_CHECK_FILE') {
    const { fileData, fileName, fileType, id, aiModel } = event.data;
    forwardToBackground(id, {
      type: 'ANALYZE_FILE',
      payload: { fileData, fileName, fileType, aiModel },
    });
  }
});
