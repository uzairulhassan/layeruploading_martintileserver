/*
 * Share dialog (templates/includes/share_modal.html) for the layers list, maps list
 * and map builder. People tab: in-app access. Share link tab: /api/share-links/.
 * An edit key is only ever shown once, right after it is created or replaced.
 */
window.ShareUi = (function () {
  let copyResetTimer = null;
  let newLinkId = null;
  let newLinkClearTimer = null;
  let cfg = null;
  let current = null; // { id, name, canManage, onRemovePerson }
  let revealedKeys = {}; // link id -> edit key, for this dialog session only
  let confirmAction = null;

  function setCount(id, count) {
    const el = document.getElementById(id);
    if (el) el.textContent = String(count || 0);
  }

  function setGenerateBusy(busy) {
    const btn = document.getElementById("external-create-btn");
    btn.disabled = !!busy;
    btn.textContent = busy ? "Creating…" : "Create link";
  }

  function setTab(tab) {
    document.querySelectorAll("[data-share-tab]").forEach((btn) => {
      const active = btn.dataset.shareTab === tab;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", String(active));
      document.getElementById(btn.getAttribute("aria-controls")).hidden = !active;
    });
  }

  function getLinkType() {
    const selected = document.querySelector('input[name="external-link-type"]:checked');
    return selected?.value === "permanent" ? "permanent" : "expiring";
  }

  function syncExpiryControls() {
    const isPermanent = getLinkType() === "permanent";
    const expiryWrap = document.getElementById("external-expiry-wrap");
    const expiryInput = document.getElementById("external-expiry");
    const permanentHint = document.getElementById("external-permanent-hint");
    expiryWrap?.classList.toggle("hidden", isPermanent);
    permanentHint?.classList.toggle("hidden", !isPermanent);
    if (expiryInput) {
      expiryInput.required = !isPermanent;
      expiryInput.disabled = isPermanent;
      if (isPermanent) expiryInput.value = "";
    }
  }

  function resetCreateForm() {
    const labelInput = document.getElementById("external-label");
    if (labelInput) labelInput.value = "";
    const editable = document.getElementById("external-editable");
    if (editable) editable.checked = false;
    const expiring = document.querySelector('input[name="external-link-type"][value="expiring"]');
    if (expiring) expiring.checked = true;
    const expiryInput = document.getElementById("external-expiry");
    const ttlHint = document.getElementById("external-ttl-hint");
    const todayRiyadh = Auth.appCalendarYmd();
    const minDay = Auth.addAppCalendarDays(todayRiyadh, 1);
    const maxDays = Auth.shareLinkMaxTtlDays();
    const maxDay = Auth.addAppCalendarDays(todayRiyadh, maxDays);
    if (expiryInput) {
      expiryInput.min = minDay;
      expiryInput.max = maxDay;
      expiryInput.value = "";
    }
    if (ttlHint) {
      ttlHint.textContent = `Choose a date up to ${maxDays} days ahead.`;
    }
    syncExpiryControls();
  }

  function bindLinkTypeControls() {
    document.querySelectorAll('input[name="external-link-type"]').forEach((input) => {
      input.addEventListener("change", syncExpiryControls);
    });
  }

  function bindTabs() {
    document.querySelectorAll("[data-share-tab]").forEach((btn) => {
      btn.addEventListener("click", () => setTab(btn.dataset.shareTab));
    });
  }

  function isInactive(link) {
    return Boolean(link?.is_expired || link?.is_blocked);
  }

  const badge = (text, tone = "") => `<span class="badge has-dot${tone && ` is-${tone}`}">${text}</span>`;

  function expiryBadge(link) {
    if (link.never_expires || !link.expires_at) return badge("Never expires", "ok");
    const date = Auth.formatAppDate(link.expires_at);
    return link.is_expired ? badge(`Expired ${date}`, "bad") : badge(`Expires ${date}`);
  }

  function emptyState(icon, message) {
    return `<li class="empty is-compact"><span class="icon-tile">${UI.icon(icon)}</span>${message}</li>`;
  }

  /** A read-only value with a copy button. ``attributes`` go on the button. */
  function copyField(label, value, attributes) {
    return `
      <div class="copy-field">
        <input class="input" type="text" readonly value="${value}" aria-label="${label}">
        <button type="button" class="btn btn-primary btn-sm" ${attributes}>${UI.icon("copy")}<span>Copy</span></button>
      </div>`;
  }

  function editKeyHtml(link) {
    const revealed = revealedKeys[link.id];
    if (revealed) {
      const key = Auth.escapeHtml(revealed);
      return `
      <div class="link-key is-revealed">
        <strong>Edit key: copy it now, it won't be shown again</strong>
        ${copyField("Edit key", key, `data-copy-key="${key}"`)}
        <p class="field-hint">Give this key to the app together with the link. Anyone holding it can change what the link shows.</p>
      </div>`;
    }
    const button = (action, label) =>
      `<button type="button" class="btn btn-sm" data-key-action="${action}" data-link-id="${link.id}">${label}</button>`;
    return `
      <div class="link-key">
        <span class="link-key-copy">${UI.icon("key")}<span>${link.editable
          ? `Edit key <code>${Auth.escapeHtml(link.edit_key_hint)}…</code>`
          : "View only. Apps can't save changes."}</span></span>
        ${link.editable ? button("replace", "Replace key") + button("remove", "Remove key") : button("issue", "Allow changes")}
      </div>`;
  }

  function linkCardHtml(link) {
    const inactive = isInactive(link);
    const isNew = newLinkId && String(link.id) === String(newLinkId);
    const url = Auth.escapeHtml(link.url);
    const copyAttributes = inactive
      ? `disabled title="${link.is_blocked ? "Blocked links can't be copied" : "Expired links can't be copied"}"`
      : `data-copy-link="${url}"`;
    const stats = usageStats(link)
      .map((stat) => `<div><dt>${stat.label}</dt><dd>${Auth.escapeHtml(stat.value)}</dd></div>`)
      .join("");
    return `
    <li class="link-card${inactive ? " is-inactive" : ""}${isNew ? " is-new" : ""}">
      <div class="link-card-head">
        <strong class="truncate">${Auth.escapeHtml(link.label || "Untitled link")}</strong>
        <button type="button" class="btn btn-sm btn-danger-soft" data-revoke-link="${link.id}">Revoke</button>
      </div>
      <div class="link-card-badges">
        ${expiryBadge(link)}
        ${link.is_blocked ? badge("Blocked", "bad") : ""}
        ${link.editable ? badge("Can save changes") : ""}
        ${isNew ? badge("Just created", "ok") : ""}
      </div>
      ${copyField("Share link", url, copyAttributes)}
      ${inactive ? "" : editKeyHtml(link)}
      <dl class="link-stats">${stats}</dl>
    </li>`;
  }

  function clearNewLinkHighlightSoon() {
    clearTimeout(newLinkClearTimer);
    if (!newLinkId) return;
    newLinkClearTimer = window.setTimeout(() => {
      newLinkId = null;
    }, 2200);
  }

  function renderLinks(listEl, links) {
    setCount("share-links-count", links.length);
    if (!links.length) {
      listEl.innerHTML = emptyState("link", "No links yet.");
      return;
    }

    const active = links.filter((link) => !isInactive(link));
    const inactive = links.filter((link) => isInactive(link));
    const sections = [];

    if (active.length) {
      sections.push(`<li class="share-group" aria-hidden="true">Active</li>`);
      sections.push(...active.map(linkCardHtml));
    }
    if (inactive.length) {
      sections.push(`<li class="share-group" aria-hidden="true">Expired or blocked</li>`);
      sections.push(...inactive.map(linkCardHtml));
    }
    listEl.innerHTML = sections.join("");

    listEl.querySelectorAll("[data-copy-link]").forEach((btn) => {
      btn.addEventListener("click", () => copyWithFeedback(btn.dataset.copyLink, btn, "Link copied."));
    });
    listEl.querySelectorAll("[data-copy-key]").forEach((btn) => {
      btn.addEventListener("click", () => copyWithFeedback(btn.dataset.copyKey, btn, "Edit key copied."));
    });
    listEl.querySelectorAll("[data-revoke-link]").forEach((btn) => {
      btn.addEventListener("click", () => confirmRevoke(btn.dataset.revokeLink));
    });
    listEl.querySelectorAll("[data-key-action]").forEach((btn) => {
      btn.addEventListener("click", () => onKeyAction(btn.dataset.keyAction, btn.dataset.linkId));
    });
    clearNewLinkHighlightSoon();
  }

  function usageStats(link) {
    const requests = Number(link.total_requests || 0).toLocaleString();
    const lastUsed = link.last_used_at ? Auth.formatAppDateTime(link.last_used_at) : "Never";
    const stats = [];
    if (link.kind === "map") {
      stats.push({ label: link.editable ? "Layers" : "Visible layers", value: String(Number(link.layer_count || 0)) });
    }
    stats.push(
      { label: "Tile requests", value: requests },
      { label: "Last used", value: lastUsed },
    );
    return stats;
  }

  function buildCreateBody() {
    const body = {
      [cfg.kind]: current.id,
      label: document.getElementById("external-label")?.value.trim() || "",
      editable: !!document.getElementById("external-editable")?.checked,
    };
    if (getLinkType() === "permanent") return { ...body, expires_at: null };

    const expiryInput = document.getElementById("external-expiry");
    const expiryValue = expiryInput?.value;
    if (!expiryValue) {
      throw new Error("Choose an expiry date.");
    }
    const minDay = expiryInput?.min;
    const maxDay = expiryInput?.max;
    if ((minDay && expiryValue < minDay) || (maxDay && expiryValue > maxDay)) {
      throw new Error(`Expiry must be between ${minDay} and ${maxDay}.`);
    }
    return { ...body, expires_at: Auth.endOfAppDayIso(expiryValue) };
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    return new Promise((resolve, reject) => {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.setAttribute("readonly", "");
      textarea.style.position = "fixed";
      textarea.style.top = "0";
      textarea.style.left = "-9999px";
      document.body.appendChild(textarea);
      textarea.focus();
      textarea.select();
      textarea.setSelectionRange(0, textarea.value.length);
      let ok = false;
      try {
        ok = document.execCommand("copy");
      } catch (err) {
        document.body.removeChild(textarea);
        reject(err);
        return;
      }
      document.body.removeChild(textarea);
      if (ok) resolve();
      else reject(new Error("copy failed"));
    });
  }

  async function copyWithFeedback(text, button, successText) {
    clearTimeout(copyResetTimer);
    try {
      await copyText(text);
      document.querySelector("#external-links-list .is-copied")?.classList.remove("is-copied");
      button.classList.add("is-copied");
      copyResetTimer = window.setTimeout(() => {
        button.classList.remove("is-copied");
      }, 1800);
      Toast.success(successText || "Copied.");
    } catch {
      Toast.error("Couldn't copy. Select the text and copy it yourself.");
    }
  }

  function renderPeopleList(shares, { canRemove = true, onRemove } = {}) {
    const list = document.getElementById("share-list");
    if (!list) return;
    const rows = shares || [];
    setCount("share-people-count", rows.length);
    if (!rows.length) {
      list.innerHTML = emptyState("users", "Not shared with anyone yet.");
      return;
    }
    list.innerHTML = rows.map((s) => Auth.renderSharePerson(s.shared_with_detail, {
      permission: s.permission,
      actionHtml: `${s.allow_public_maps ? `<span class="badge" title="Their maps' share links may show this layer">In their links</span>` : ""}${canRemove
        ? `<button type="button" class="btn btn-sm btn-danger-soft" data-remove-share="${s.shared_with_detail.id}">Remove</button>`
        : ""}`,
    })).join("");
    list.querySelectorAll("[data-remove-share]").forEach((btn) => {
      btn.addEventListener("click", () => onRemove?.(btn.dataset.removeShare));
    });
  }

  function linksUrl() {
    return `/api/share-links/?${cfg.kind}=${encodeURIComponent(current.id)}`;
  }

  async function loadShareLinks() {
    const list = document.getElementById("external-links-list");
    if (!list || !current?.canManage) return;
    list.innerHTML = `<li class="empty is-compact">Loading…</li>`;
    const res = await Auth.apiFetch(linksUrl());
    if (!res.ok) {
      list.innerHTML = `<li class="empty is-compact">Couldn't load share links.</li>`;
      return;
    }
    renderLinks(list, await res.json());
  }

  function openConfirm({ title, desc, label, button, action }) {
    document.getElementById("share-confirm-title").textContent = title;
    document.getElementById("share-confirm-desc").textContent = desc;
    document.getElementById("share-confirm-label").textContent = label;
    document.getElementById("share-confirm-btn").textContent = button;
    confirmAction = action;
    Auth.openModal("share-confirm-modal");
  }

  function confirmRevoke(linkId) {
    openConfirm({
      title: "Revoke link",
      desc: "Anyone using it loses access right away.",
      label: "You're about to revoke this link",
      button: "Revoke link",
      action: async () => {
        const res = await Auth.apiFetch(`/api/share-links/${linkId}/`, { method: "DELETE" });
        if (!res.ok && res.status !== 204) {
          throw new Error(await Toast.fromResponse(res, "Couldn't revoke link."));
        }
        delete revealedKeys[linkId];
        return "Link revoked.";
      },
    });
  }

  async function issueKey(linkId) {
    const res = await Auth.apiFetch(`/api/share-links/${linkId}/edit-key/`, { method: "POST" });
    if (!res.ok) throw new Error(await Toast.fromResponse(res, "Couldn't create an edit key."));
    const data = await res.json();
    revealedKeys[linkId] = data.edit_key;
  }

  function onKeyAction(action, linkId) {
    if (action === "issue") {
      issueKey(linkId)
        .then(loadShareLinks)
        .then(() => Toast.success("Edit key created. Copy it now."))
        .catch((err) => Toast.error(err.message || "Couldn't create an edit key."));
      return;
    }
    if (action === "replace") {
      openConfirm({
        title: "Replace edit key",
        desc: "Apps using the current key can no longer save changes.",
        label: "You're about to replace this link's edit key",
        button: "Replace key",
        action: async () => {
          await issueKey(linkId);
          return "New edit key created. Copy it now.";
        },
      });
      return;
    }
    openConfirm({
      title: "Remove edit key",
      desc: "The link keeps working, but apps can no longer save changes.",
      label: "You're about to remove this link's edit key",
      button: "Remove key",
      action: async () => {
        const res = await Auth.apiFetch(`/api/share-links/${linkId}/edit-key/`, { method: "DELETE" });
        if (!res.ok && res.status !== 204) {
          throw new Error(await Toast.fromResponse(res, "Couldn't remove the edit key."));
        }
        delete revealedKeys[linkId];
        return "Edit key removed.";
      },
    });
  }

  /**
   * Open the dialog for one layer or map.
   * @param {{id: string, name?: string, shares?: object[], canManage?: boolean, onRemovePerson?: Function}} target
   */
  function open(target) {
    current = { canManage: true, ...target };
    revealedKeys = {};
    const owner = !!current.canManage;
    document.getElementById("share-people-owner")?.classList.toggle("hidden", !owner);
    document.getElementById("share-people-viewer")?.classList.toggle("hidden", owner);
    document.getElementById("external-owner-only")?.classList.toggle("hidden", !owner);
    document.getElementById("external-viewer-note")?.classList.toggle("hidden", owner);

    const search = document.getElementById("share-search");
    const results = document.getElementById("share-results");
    const submit = document.getElementById("share-submit");
    const allowPublic = document.getElementById("share-allow-public-maps");
    if (search) search.value = "";
    if (results) results.innerHTML = "";
    if (submit) submit.disabled = true;
    if (allowPublic) allowPublic.checked = false;
    clearTimeout(newLinkClearTimer);
    newLinkId = null;
    setGenerateBusy(false);
    resetCreateForm();
    setTab("people");
    const sub = document.getElementById("share-modal-sub");
    if (sub) sub.textContent = current.name ? `Sharing "${current.name}"` : "Invite people or create a link";

    renderPeople(current.shares);
    loadShareLinks();
    Auth.openModal("share-modal");
  }

  function renderPeople(shares) {
    if (!current) return;
    current.shares = shares || [];
    renderPeopleList(current.shares, { canRemove: !!current.canManage, onRemove: current.onRemovePerson });
  }

  /**
   * Bind the dialog once per page.
   * @param {{kind: "layer"|"map", shareUrl: Function, shareSuccess?: string, shareError?: string, afterPeopleChange?: Function}} config
   */
  function bindModal(config) {
    cfg = config;
    bindTabs();
    bindLinkTypeControls();

    let searchTimeout;
    let selectedUser = null;

    document.getElementById("share-search")?.addEventListener("input", (event) => {
      clearTimeout(searchTimeout);
      const query = event.target.value.trim();
      const box = document.getElementById("share-results");
      selectedUser = null;
      const submit = document.getElementById("share-submit");
      if (submit) submit.disabled = true;
      if (!query) {
        if (box) box.innerHTML = "";
        return;
      }
      searchTimeout = setTimeout(async () => {
        const res = await Auth.apiFetch(`/api/auth/users/?search=${encodeURIComponent(query)}`);
        const data = await res.json();
        const results = data.results || data;
        if (!box) return;
        if (!results.length) {
          box.innerHTML = `<p class="field-hint">No one matches that name.</p>`;
          return;
        }
        box.innerHTML = `${results.map(Auth.renderShareHit).join("")}`;
        box.querySelectorAll("[data-user-id]").forEach((row) => {
          row.addEventListener("click", () => {
            selectedUser = results.find((u) => String(u.id) === row.dataset.userId);
            document.getElementById("share-search").value =
              selectedUser.display_name || selectedUser.username;
            box.innerHTML = "";
            if (submit) submit.disabled = false;
          });
        });
      }, 250);
    });

    document.getElementById("share-submit")?.addEventListener("click", async () => {
      if (!selectedUser || !current?.canManage) return;
      const btn = document.getElementById("share-submit");
      btn.disabled = true;
      try {
        const body = {
          shared_with: selectedUser.id,
          permission: document.getElementById("share-permission")?.value || "view",
        };
        const allowPublic = document.getElementById("share-allow-public-maps");
        if (allowPublic) body.allow_public_maps = allowPublic.checked;
        const res = await Auth.apiFetch(cfg.shareUrl(current.id), { method: "POST", body });
        if (!res.ok) {
          throw new Error(await Toast.fromResponse(res, cfg.shareError || "Couldn't share."));
        }
        selectedUser = null;
        document.getElementById("share-search").value = "";
        if (allowPublic) allowPublic.checked = false;
        btn.disabled = true;
        await cfg.afterPeopleChange?.(current.id);
        Toast.success(cfg.shareSuccess || "Shared.");
      } catch (err) {
        Toast.error(err.message || cfg.shareError || "Couldn't share.");
        btn.disabled = false;
      }
    });

    document.getElementById("external-create-btn")?.addEventListener("click", async () => {
      if (!current?.canManage) return;
      let body;
      try {
        body = buildCreateBody();
      } catch (err) {
        Toast.error(err.message || "Couldn't create the link.");
        return;
      }

      setGenerateBusy(true);
      try {
        const res = await Auth.apiFetch("/api/share-links/", { method: "POST", body });
        if (!res.ok) {
          throw new Error(await Toast.fromResponse(res, "Couldn't create the link."));
        }
        const created = await res.json();
        newLinkId = created.id;
        if (created.edit_key) revealedKeys[created.id] = created.edit_key;
        resetCreateForm();
        await loadShareLinks();
        Toast.success(created.edit_key ? "Link created. Copy the edit key now." : "Link created.");
      } catch (err) {
        Toast.error(err.message || "Couldn't create the link.");
      } finally {
        setGenerateBusy(false);
      }
    });

    document.getElementById("share-confirm-btn")?.addEventListener("click", async () => {
      if (!confirmAction) return;
      const btn = document.getElementById("share-confirm-btn");
      btn.disabled = true;
      try {
        const message = await confirmAction();
        confirmAction = null;
        Auth.closeModal("share-confirm-modal");
        await loadShareLinks();
        Toast.success(message);
      } catch (err) {
        Toast.error(err.message || "Something went wrong.");
      } finally {
        btn.disabled = false;
      }
    });
  }

  return {
    bindModal,
    open,
    renderPeople,
  };
})();
