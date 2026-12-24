/** Maps page: map cards, new map, delete and sharing. */

let CURRENT_MAPS = [];
let MAP_FILTER = "all";
let MAP_SEARCH = "";

function findMap(id) {
  return CURRENT_MAPS.find((m) => String(m.id) === String(id));
}

async function loadMaps() {
  try {
    const res = await Auth.apiFetch("/api/maps/?page_size=500");
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't load maps."));
    }
    const data = await res.json();
    CURRENT_MAPS = data.results || data;
    renderMaps();
  } catch (err) {
    Toast.error(err.message || "Couldn't load maps.");
    CURRENT_MAPS = [];
    renderMaps();
  }
}

function filteredMaps() {
  let maps = CURRENT_MAPS;
  if (MAP_FILTER === "owned") {
    maps = maps.filter((map) => map.my_permission === "owner");
  } else if (MAP_FILTER === "shared") {
    maps = maps.filter((map) => map.my_permission !== "owner");
  }
  const q = MAP_SEARCH.trim().toLowerCase();
  if (q) {
    maps = maps.filter((map) => String(map.name || "").toLowerCase().includes(q));
  }
  return maps;
}

function emptyMapsHtml() {
  if (MAP_SEARCH.trim()) return { icon: "search", title: "No matching maps", body: "Try another search." };
  if (MAP_FILTER === "shared") return { icon: "users", title: "No shared maps", body: "Maps others share with you show up here." };
  if (MAP_FILTER === "owned") return { icon: "map", title: "No maps of your own yet", body: "Create a map to get started." };
  return { icon: "map", title: "No maps yet", body: "Create a map to bring your layers together." };
}

function mapCardHtml(map) {
  const esc = Auth.escapeHtml;
  const isOwner = map.my_permission === "owner";
  const count = map.map_layers.length;
  const owner = isOwner || !map.owner_detail ? "" : `, by ${esc(map.owner_detail.display_name)}`;
  const action = (name, icon, label, extra = "") =>
    `<button type="button" class="icon-btn${extra}" data-action="${name}" data-id="${map.id}" aria-label="${label} ${esc(map.name)}" title="${label}">${UI.icon(icon)}</button>`;
  return `
    <article class="card map-card">
      <div class="map-art">${UI.mapStack(Auth.mapLayers(map))}</div>
      <div class="map-body">
        <h2 class="truncate"><a href="/maps/${map.id}/" title="${esc(map.name)}">${esc(map.name)}</a></h2>
        <p class="map-meta">${count} ${count === 1 ? "layer" : "layers"}${owner}</p>
      </div>
      <div class="map-foot">
        <span class="badge has-dot" data-perm="${esc(map.my_permission || "")}">${esc(Auth.accessLabel(map.my_permission))}</span>
        ${isOwner ? `<div class="map-foot-actions">${action("share", "share", "Share")}${action("delete", "trash", "Delete", " is-danger")}</div>` : ""}
      </div>
    </article>`;
}

function renderMaps() {
  const grid = document.getElementById("maps-grid");
  const maps = filteredMaps();
  if (maps.length) {
    grid.innerHTML = maps.map(mapCardHtml).join("");
  } else {
    const empty = emptyMapsHtml();
    const canCreate = !MAP_SEARCH.trim() && MAP_FILTER !== "shared";
    grid.innerHTML = `<div class="card empty"><span class="icon-tile">${UI.icon(empty.icon)}</span><strong>${empty.title}</strong><span>${empty.body}</span>${canCreate ? `<button type="button" class="btn btn-primary" data-new-map>${UI.icon("plus")}New map</button>` : ""}</div>`;
  }

  grid.querySelector("[data-new-map]")?.addEventListener("click", openCreateMapModal);
  grid.querySelectorAll("[data-action]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const map = findMap(btn.dataset.id);
      if (btn.dataset.action === "share") openShareModal(map);
      if (btn.dataset.action === "delete") openDeleteModal(map);
    });
  });
}

document.querySelectorAll("[data-map-filter]").forEach((btn) => {
  btn.addEventListener("click", () => {
    MAP_FILTER = btn.dataset.mapFilter;
    document.querySelectorAll("[data-map-filter]").forEach((item) => {
      const active = item === btn;
      item.classList.toggle("is-active", active);
      item.setAttribute("aria-pressed", String(active));
    });
    renderMaps();
  });
});

document.getElementById("maps-search")?.addEventListener("input", (event) => {
  MAP_SEARCH = event.target.value || "";
  renderMaps();
});

function openDeleteModal(map) {
  document.getElementById("delete-id").value = map.id;
  document.getElementById("delete-map-name").textContent = map.name;
  Auth.openModal("delete-modal");
}

document.getElementById("delete-confirm").addEventListener("click", async () => {
  const id = document.getElementById("delete-id").value;
  const btn = document.getElementById("delete-confirm");
  btn.disabled = true;
  try {
    const res = await Auth.apiFetch(`/api/maps/${id}/`, { method: "DELETE" });
    if (!res.ok && res.status !== 204) {
      throw new Error(await Toast.fromResponse(res, "Couldn't delete map."));
    }
    Auth.closeModal("delete-modal");
    await loadMaps();
    Toast.success("Map deleted.");
  } catch (err) {
    Toast.error(err.message || "Couldn't delete map.");
  } finally {
    btn.disabled = false;
  }
});

async function removeMapShare(mapId, userId) {
  try {
    const res = await Auth.apiFetch(`/api/maps/${mapId}/unshare/`, {
      method: "POST",
      body: { user_id: userId },
    });
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't remove access."));
    }
    await loadMaps();
    ShareUi.renderPeople(findMap(mapId)?.shares);
    Toast.success("Access removed.");
  } catch (err) {
    Toast.error(err.message || "Couldn't remove access.");
  }
}

function openShareModal(map) {
  if (map.my_permission !== "owner") {
    Toast.error("Only the map owner can share this map.");
    return;
  }
  ShareUi.open({
    id: map.id,
    name: map.name,
    shares: map.shares,
    onRemovePerson: (userId) => removeMapShare(map.id, userId),
  });
}

ShareUi.bindModal({
  kind: "map",
  shareUrl: (id) => `/api/maps/${id}/share/`,
  shareSuccess: "Map shared.",
  shareError: "Couldn't share map.",
  afterPeopleChange: async (mapId) => {
    await loadMaps();
    ShareUi.renderPeople(findMap(mapId)?.shares);
  },
});

function openCreateMapModal() {
  document.getElementById("create-map-form").reset();
  Auth.openModal("create-map-modal");
}

document.getElementById("open-create-map-modal").addEventListener("click", openCreateMapModal);

document.getElementById("create-map-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = document.getElementById("new-map-name").value.trim();
  const submitBtn = document.getElementById("create-map-submit");
  if (!name) {
    Toast.error("Give the map a name.");
    return;
  }
  submitBtn.disabled = true;
  try {
    const res = await Auth.apiFetch("/api/maps/", {
      method: "POST",
      body: {
        name,
        basemap_style: "mapbox://styles/mapbox/streets-v12",
        center_lng: 0,
        center_lat: 0,
        zoom: 2,
      },
    });
    if (!res.ok) {
      throw new Error(await Toast.fromResponse(res, "Couldn't create map."));
    }
    const data = await res.json();
    Toast.flash("Map created.");
    window.location.href = `/maps/${data.id}/`;
  } catch (err) {
    Toast.error(err.message || "Couldn't create map.");
  } finally {
    submitBtn.disabled = false;
  }
});

document.addEventListener("DOMContentLoaded", () => {
  loadMaps();
  const params = new URLSearchParams(window.location.search);
  if (params.get("new") === "1") {
    openCreateMapModal();
    window.history.replaceState({}, "", "/maps/");
  }
});
