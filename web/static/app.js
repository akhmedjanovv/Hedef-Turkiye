/* Small helpers for the platform's forms. Every page works without them too. */
(function () {
  "use strict";

  // The page opened from the bot's link signs in by itself.
  document.querySelectorAll("form[data-autosubmit]").forEach(function (form) {
    form.submit();
  });

  // Ask before deleting or closing something (the question sits on the form or on the button).
  document.addEventListener("submit", function (event) {
    var button = event.submitter;
    var question = (button && button.getAttribute("data-confirm")) || event.target.getAttribute("data-confirm");
    if (question && !window.confirm(question)) {
      event.preventDefault();
    }
  });

  // Filters apply as soon as a value changes.
  document.querySelectorAll("form[data-autofilter]").forEach(function (form) {
    form.addEventListener("change", function () { form.submit(); });
  });

  // «+ Янги ...» in a contact list shows the fields for a new contact.
  document.querySelectorAll("[data-contact-picker]").forEach(function (box) {
    var select = box.querySelector("select");
    var extra = box.querySelector("[data-new-contact]");
    if (!select || !extra) { return; }
    function sync() { extra.hidden = select.value !== "new"; }
    select.addEventListener("change", sync);
    sync();
  });

  // ---- amounts: same rules as web/money.py parse_amount ----
  function parseAmount(raw) {
    var text = String(raw || "").replace(/[\s  '’$€₺£₽₸]/g, "");
    if (!/^\d[\d.,]*$/.test(text) || /[.,]$/.test(text)) { return null; }
    var last = Math.max(text.lastIndexOf("."), text.lastIndexOf(","));
    if (last < 0) { return Number(text); }
    var tail = text.slice(last + 1);
    var kinds = (text.indexOf(".") >= 0 ? 1 : 0) + (text.indexOf(",") >= 0 ? 1 : 0);
    if (kinds === 1 && tail.length === 3) { return Number(text.replace(/[.,]/g, "")); }
    if (tail.length > 2) { return null; }
    return Number(text.slice(0, last).replace(/[.,]/g, "") + "." + tail);
  }
  function formatAmount(value) {
    var fixed = (Math.round(value * 100) / 100).toFixed(2);
    return fixed.slice(-3) === ".00" ? fixed.slice(0, -3) : fixed.replace(".", ",");
  }
  function readRates(form) {
    try { return JSON.parse(form.getAttribute("data-rates") || "{}"); } catch (e) { return {}; }
  }
  function currencyOf(select) {
    var option = select && select.options[select.selectedIndex];
    return option ? (option.getAttribute("data-currency") || "") : "";
  }
  function convert(value, from, to, rates) {
    var rateFrom = Number(rates[from]), rateTo = Number(rates[to]);
    if (!rateFrom || !rateTo) { return null; }
    return value / rateFrom * rateTo;
  }
  function symbolOf(form, currency) {
    var symbols = {};
    try { symbols = JSON.parse(form.getAttribute("data-symbols") || "{}"); } catch (e) { symbols = {}; }
    return symbols[currency] || currency;
  }

  // Forms with a currency list (contracts, transfers): the amount fields show its symbol.
  document.querySelectorAll("form[data-currency-form]").forEach(function (form) {
    var select = form.querySelector("select[name=currency]");
    if (!select) { return; }
    function sync() {
      form.querySelectorAll("[data-currency-label]").forEach(function (label) {
        label.textContent = select.value ? symbolOf(form, select.value) : "";
      });
    }
    select.addEventListener("change", sync);
    sync();
  });

  // Income / expense form: the account's currency, and the amount in the contract's currency.
  document.querySelectorAll("form[data-money-form]").forEach(function (form) {
    var rates = readRates(form);
    var account = form.querySelector("select[name=account_id]");
    var amount = form.querySelector("input[name=amount]");
    var linkBox = form.querySelector("[data-link-amount]");
    var linkInput = linkBox ? linkBox.querySelector("input") : null;
    var linkCurrency = form.getAttribute("data-link-currency") || "";
    var touched = linkInput && linkInput.value !== "";
    if (linkInput) { linkInput.addEventListener("input", function () { touched = linkInput.value !== ""; }); }

    function sync() {
      var currency = currencyOf(account);
      var label = amount && amount.parentNode.querySelector("[data-currency-label]");
      if (label) { label.textContent = currency ? symbolOf(form, currency) : ""; }
      if (!linkBox) { return; }
      var differs = linkCurrency && currency && currency !== linkCurrency;
      linkBox.hidden = !differs;
      if (differs && !touched) {
        var value = parseAmount(amount.value);
        var converted = value === null ? null : convert(value, currency, linkCurrency, rates);
        linkInput.value = converted === null ? "" : formatAmount(converted);
      }
    }
    if (account) { account.addEventListener("change", sync); }
    if (amount) { amount.addEventListener("input", sync); }
    sync();
  });

  // Moving money between cash desks: the second amount only when the currencies differ.
  document.querySelectorAll("form[data-move-form]").forEach(function (form) {
    var rates = readRates(form);
    var from = form.querySelector("select[name=from_account]");
    var to = form.querySelector("select[name=to_account]");
    var amountFrom = form.querySelector("input[name=amount_from]");
    var box = form.querySelector("[data-amount-to]");
    var amountTo = box.querySelector("input");
    var touched = amountTo.value !== "";
    amountTo.addEventListener("input", function () { touched = amountTo.value !== ""; });

    function sync() {
      var cFrom = currencyOf(from), cTo = currencyOf(to);
      var labelFrom = amountFrom.parentNode.querySelector("[data-currency-label]");
      var labelTo = amountTo.parentNode.querySelector("[data-currency-label]");
      if (labelFrom) { labelFrom.textContent = cFrom ? symbolOf(form, cFrom) : ""; }
      if (labelTo) { labelTo.textContent = cTo ? symbolOf(form, cTo) : ""; }
      var differs = cFrom && cTo && cFrom !== cTo;
      box.hidden = !differs;
      if (differs && !touched) {
        var value = parseAmount(amountFrom.value);
        var converted = value === null ? null : convert(value, cFrom, cTo, rates);
        amountTo.value = converted === null ? "" : formatAmount(converted);
      }
    }
    from.addEventListener("change", sync);
    to.addEventListener("change", sync);
    amountFrom.addEventListener("input", sync);
    sync();
  });

  // ---- the platform as an app on the phone ----
  var standalone = (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches) ||
    window.navigator.standalone === true;
  var ua = navigator.userAgent;
  var isIos = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);

  // The service worker makes the platform installable and shows a page when there is no internet.
  if ("serviceWorker" in navigator && window.isSecureContext) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(function () {});
    });
  }

  // «Install the app»: Chrome may offer it itself; otherwise the banner says which menu item to tap.
  var banner = document.querySelector("[data-install]");
  var HIDE_KEY = "hisob-install-hidden-until";
  function hiddenByPerson() {
    try { return Date.now() < Number(window.localStorage.getItem(HIDE_KEY) || 0); } catch (e) { return false; }
  }
  if (banner && !standalone && !hiddenByPerson()) {
    var installButton = banner.querySelector("[data-install-button]");
    var openChrome = banner.querySelector("[data-open-chrome]");
    var copyLink = banner.querySelector("[data-copy-link]");
    var copied = banner.querySelector("[data-copied]");
    var isAndroid = /Android/.test(ua);
    // Apps' own browsers (Telegram, Instagram...) cannot install: the page must be opened in Chrome or Safari.
    var inAppBrowser = /Telegram|Instagram|FBAN|FBAV|Line\/|; wv\)/.test(ua) || (isIos && !/Safari\//.test(ua));
    var isChrome = isAndroid && /Chrome\/\d/.test(ua) && !/SamsungBrowser|YaBrowser|MiuiBrowser|OPR\/|EdgA|Firefox/.test(ua);
    var home = window.location.origin + "/";
    var deferredPrompt = null;
    var showBanner = function (kind) {
      banner.querySelectorAll("[data-install-for]").forEach(function (text) {
        text.hidden = text.getAttribute("data-install-for") !== kind;
      });
      banner.querySelectorAll("[data-on]").forEach(function (part) {
        part.hidden = part.getAttribute("data-on") !== (isIos ? "ios" : "android");
      });
      installButton.hidden = kind !== "prompt";
      // In Telegram's browser (or Samsung's, Yandex's...) one tap opens the platform in Chrome.
      openChrome.hidden = !(isAndroid && kind !== "prompt" && (inAppBrowser || !isChrome));
      copyLink.hidden = kind !== "inapp";
      openChrome.parentNode.hidden = openChrome.hidden && copyLink.hidden;
      // Telegram may show the page in a Chrome tab of its own: its menu has «Open in Chrome», not «Install».
      banner.querySelector("[data-chrome-hint]").hidden = !(isChrome && !inAppBrowser);
      if (kind === "prompt" && !/Android|iPhone|iPad|Mobile/.test(ua)) {
        var title = banner.querySelector("[data-install-title]");
        title.textContent = title.getAttribute("data-install-title");  // Chrome or Edge on a computer
      }
      banner.hidden = false;
    };
    window.addEventListener("beforeinstallprompt", function (event) {
      event.preventDefault();
      deferredPrompt = event;
      showBanner("prompt");
    });
    installButton.addEventListener("click", function () {
      if (!deferredPrompt) { return; }
      deferredPrompt.prompt();
      deferredPrompt.userChoice.then(function (choice) {
        if (choice.outcome === "accepted") { banner.hidden = true; }
        deferredPrompt = null;
      });
    });
    window.addEventListener("appinstalled", function () { banner.hidden = true; });
    // Android opens an «intent:» address in the app it names: here Chrome, with the platform's home page.
    var url = new URL(home);
    openChrome.href = "intent://" + url.host + url.pathname + "#Intent;scheme=" + url.protocol.replace(":", "") +
      ";package=com.android.chrome;S.browser_fallback_url=" + encodeURIComponent(home) + ";end";
    copyLink.addEventListener("click", function () {
      var done = function () { copied.hidden = false; };
      var byHand = function () {  // an app's browser may not allow the clipboard
        var field = document.createElement("textarea");
        field.value = home;
        field.setAttribute("readonly", "");
        field.className = "offscreen";
        document.body.appendChild(field);
        field.select();
        var ok = false;
        try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
        field.remove();
        if (ok) { done(); } else { window.prompt("", home); }
      };
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(home).then(done, byHand);
      } else {
        byHand();
      }
    });
    banner.querySelector("[data-install-close]").addEventListener("click", function () {
      banner.hidden = true;
      try { window.localStorage.setItem(HIDE_KEY, String(Date.now() + 14 * 24 * 3600 * 1000)); } catch (e) {}
    });
    // Menu items as the phone shows them: English unless the phone speaks Russian or Turkish.
    var lang = (navigator.language || "").toLowerCase();
    var labels = lang.indexOf("ru") === 0
      ? [["[data-a2hs]", "На экран «Домой»"], ["[data-install-app]", "Установить приложение"],
        ["[data-add-home]", "Добавить на главный экран"], ["[data-open-in-chrome]", "Открыть в Chrome"]]
      : lang.indexOf("tr") === 0
        ? [["[data-a2hs]", "Ana Ekrana Ekle"], ["[data-install-app]", "Uygulamayı yükle"], ["[data-add-home]", "Ana ekrana ekle"],
          ["[data-open-in-chrome]", "Chrome'da aç"]]
        : [];
    labels.forEach(function (pair) {
      banner.querySelectorAll(pair[0]).forEach(function (item) { item.textContent = pair[1]; });
    });
    if (inAppBrowser) {
      showBanner("inapp");
    } else if (isIos) {
      showBanner("ios");
    } else if (isAndroid && !deferredPrompt) {
      showBanner("android");  // Chrome may still offer its own «Install» later: then the button replaces this
    }
  }

  // Signing in inside the app: wait until the bot confirms, then the page signs in by itself.
  var waiting = document.querySelector("[data-app-login]");
  if (waiting) {
    var botLink = waiting.querySelector("[data-tg-link]");
    if (botLink && isIos && standalone) {
      // The app on an iPhone home screen opens Telegram directly (a t.me page would open in a browser sheet).
      botLink.href = botLink.getAttribute("data-tg-link");
    }
    var asking = false;
    var ask = function () {
      if (asking || document.hidden) { return; }
      asking = true;
      fetch("/login/wait/state", { credentials: "same-origin", cache: "no-store" })
        .then(function (response) { return response.json(); })
        .then(function (data) {
          asking = false;
          if (data.state !== "waiting") { window.location.replace("/login/wait"); }
        }, function () { asking = false; });
    };
    window.setInterval(ask, 2500);
    document.addEventListener("visibilitychange", ask);
    window.addEventListener("focus", ask);
  }

  // The offline page: try again by hand, or by itself when the internet is back.
  if (document.querySelector("[data-offline]")) {
    document.querySelectorAll("[data-reload]").forEach(function (button) {
      button.addEventListener("click", function () { window.location.reload(); });
    });
    document.querySelectorAll("[data-back]").forEach(function (button) {
      button.addEventListener("click", function () {
        if (window.history.length > 1) { window.history.back(); } else { window.location.href = "/"; }
      });
    });
    // The phone may have been online all along (the server was down): ask the server itself, too.
    var reloadWhenBack = function () {
      fetch("/health", { cache: "no-store" }).then(function (response) {
        if (response.ok) { window.location.reload(); }
      }, function () {});
    };
    window.setInterval(reloadWhenBack, 5000);
    window.addEventListener("online", reloadWhenBack);
  }
})();
