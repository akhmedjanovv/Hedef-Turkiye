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
})();
