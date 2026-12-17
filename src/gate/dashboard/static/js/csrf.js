(() => {
  "use strict";

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  function showToast(code, message, correlationId) {
    const region = document.getElementById("toast-region");
    if (!region) return;
    const article = document.createElement("article");
    article.className = "gate-alert gate-alert-error";
    article.setAttribute("role", "alert");

    const strong = document.createElement("strong");
    strong.textContent = (code || "ERROR") + ": ";
    article.appendChild(strong);

    const span = document.createElement("span");
    span.textContent = message || "Request failed.";
    article.appendChild(span);

    if (correlationId) {
      const small = document.createElement("small");
      small.className = "muted";
      small.textContent = " (Ref: " + correlationId + ")";
      article.appendChild(small);
    }

    region.replaceChildren(article);
  }

  document.addEventListener("htmx:configRequest", (event) => {
    const token = getCsrfToken();
    if (token && event.detail && event.detail.headers) {
      event.detail.headers["X-CSRFToken"] = token;
    }
  });

  document.addEventListener("htmx:responseError", (event) => {
    const xhr = event.detail && event.detail.xhr;
    if (!xhr) return;
    try {
      const payload = JSON.parse(xhr.responseText);
      if (payload && payload.error) {
        showToast(payload.error.code, payload.error.message, payload.error.correlation_id);
        return;
      }
    } catch (_err) {
      // Fallback to status message if response is HTML or plain text
    }
    showToast("HTTP_" + xhr.status, xhr.statusText || "Request failed", "");
  });

  window.gateFetch = async function gateFetch(url, options = {}) {
    const headers = new Headers(options.headers || {});
    const method = (options.method || "GET").toUpperCase();
    if (method !== "GET" && method !== "HEAD" && method !== "OPTIONS") {
      const token = getCsrfToken();
      if (token && !headers.has("X-CSRFToken")) {
        headers.set("X-CSRFToken", token);
      }
    }
    const resp = await fetch(url, { ...options, headers, credentials: "same-origin" });
    if (!resp.ok) {
      let errPayload = null;
      try {
        errPayload = await resp.json();
      } catch (_err) {
        errPayload = null;
      }
      if (errPayload && errPayload.error) {
        showToast(errPayload.error.code, errPayload.error.message, errPayload.error.correlation_id);
        throw new Error(errPayload.error.message);
      }
      showToast("HTTP_" + resp.status, resp.statusText || "Request failed", "");
      throw new Error("HTTP " + resp.status);
    }
    return resp;
  };
})();
