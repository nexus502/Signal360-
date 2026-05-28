const storyGrid = document.querySelector("#storyGrid");
const storyDetail = document.querySelector("#storyDetail");
const searchInput = document.querySelector("#searchInput");
const filterButtons = document.querySelectorAll("[data-filter]");
const primaryNav = document.querySelector("#primaryNav");
const trendsRail = document.querySelector("#trendsRail");
const locationSelect = document.querySelector("#locationSelect");
const locationChips = document.querySelector("#locationChips");
const sourceUpdateCount = document.querySelector("#sourceUpdateCount");
const clusterCount = document.querySelector("#clusterCount");
const reviewCount = document.querySelector("#reviewCount");
const verifiedPercent = document.querySelector("#verifiedPercent");
const developingPercent = document.querySelector("#developingPercent");
const reviewPercent = document.querySelector("#reviewPercent");
const indiaStories = document.querySelector("#indiaStories");
const worldStories = document.querySelector("#worldStories");
const businessStories = document.querySelector("#businessStories");
const sportsStories = document.querySelector("#sportsStories");
const scienceTechStories = document.querySelector("#scienceTechStories");
const explainerStories = document.querySelector("#explainerStories");
const worldSummary = document.querySelector("#worldSummary");
const explainerSection = document.querySelector("#explainers");
const sourceMix = document.querySelector("#sourceMix");

let activeStories = stories.slice();
let activeTrends = [];
let activeLocations = [];
let storyOffset = 0;
let totalStories = activeStories.length;
const PAGE_SIZE = 650;

function storyLocation(story) {
  return story.location || story.region || "India";
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function safeUrl(value) {
  const url = String(value || "#");
  if (url === "#") return "#";
  try {
    const parsed = new URL(url, window.location.href);
    return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : "#";
  } catch {
    return "#";
  }
}

function explainerStoriesForFilter() {
  return activeStories.filter((story) => {
    const hasEditorImpact = story.why && story.why !== "Impact note pending editor review.";
    const hasExplainerLabel = story.topic === "Explainer" || story.topic === "Explainers";
    return hasExplainerLabel && hasEditorImpact;
  });
}

function categoryCount(filter) {
  if (filter === "All") return activeStories.length;
  if (filter === "India") return activeStories.filter((story) => story.region === "India").length;
  if (filter === "World") return activeStories.filter((story) => story.region === "Global" || story.topic === "World").length;
  if (filter === "Explainers") return explainerStoriesForFilter().length;
  return activeStories.filter((story) => story.topic === filter || story.region === filter).length;
}

function locationCount(location) {
  if (location === "All") return activeStories.length;
  return activeStories.filter((story) => storyLocation(story) === location).length;
}

function badgeClass(status) {
  return status.toLowerCase() === "verified" ? "" : status.toLowerCase();
}

function renderCards(items = activeStories) {
  if (!items.length) {
    const selectedLocation = locationSelect?.value || "All";
    const activeFilter = document.querySelector("[data-filter].active")?.dataset.filter || "All";
    const activeLocationNames = new Set(
      activeStories
        .map((story) => storyLocation(story))
        .filter((location) => location && !["India", "Global"].includes(location))
    );
    const locationHint = selectedLocation !== "All" && !activeLocationNames.has(selectedLocation)
      ? `<p>${escapeHtml(selectedLocation)} has no live clusters in the current 24-hour feed.</p>`
      : `<p>No clusters match ${escapeHtml(activeFilter)}${selectedLocation !== "All" ? ` in ${escapeHtml(selectedLocation)}` : ""} right now.</p>`;
    storyGrid.innerHTML = `
      <div class="empty-state rich-empty-state">
        <strong>No story clusters match this view.</strong>
        ${locationHint}
        <button type="button" id="resetView">Show all live clusters</button>
      </div>
    `;
    return;
  }

  storyGrid.innerHTML = items.map((story) => `
    <article class="story-card">
      <header>
        <span class="badge ${badgeClass(story.status)}">${story.status}</span>
        <span class="badge">${escapeHtml(story.topic)}</span>
      </header>
      <div class="quality-strip" title="${escapeHtml(story.story_quality_reason || "Quality score")}">
        <span>Quality ${escapeHtml(story.story_quality_score ?? 50)}</span>
        <meter min="0" max="100" value="${escapeHtml(story.story_quality_score ?? 50)}"></meter>
      </div>
      <h3>${escapeHtml(story.headline)}</h3>
      <p>${escapeHtml(story.summary)}</p>
      <div class="meta-row">
        <span>${escapeHtml(story.sources)} sources</span>
        <span>Updated ${escapeHtml(story.updated)}</span>
        <span>${escapeHtml(storyLocation(story))}</span>
        <span>${escapeHtml(story.credibility)}</span>
      </div>
      <button class="open-story" type="button" data-story="${escapeHtml(story.id)}">60-sec brief</button>
    </article>
  `).join("");
}

function renderTrends() {
  if (!activeTrends.length) {
    trendsRail.innerHTML = "";
    return;
  }
  trendsRail.innerHTML = `
    <div>
      <span>Top trends</span>
      ${activeTrends.slice(0, 14).map((trend) => `
        <button type="button" data-trend="${trend.label}">
          ${escapeHtml(trend.label)}
          <small>${escapeHtml(trend.story_count)}</small>
        </button>
      `).join("")}
    </div>
  `;
}

function renderDetail(story) {
  if (!story) {
    storyDetail.innerHTML = '<div class="empty-state">No live story selected. Run <code>py -3 server.py ingest</code> to fetch current RSS items.</div>';
    return;
  }
  storyDetail.innerHTML = `
    <div class="detail-grid">
      <div class="detail-stack">
        <div>
          <p class="kicker">${escapeHtml(story.topic)} cluster</p>
          <h2>${escapeHtml(story.headline)}</h2>
          <p class="location-note">${escapeHtml(storyLocation(story))} · ${escapeHtml(story.region)}</p>
        </div>
        <div class="brief-box">
          <h3>60-second brief</h3>
          <p>${escapeHtml(story.brief)}</p>
        </div>
        <div class="detail-card">
          <h3>Why it matters</h3>
          <p>${escapeHtml(story.why)}</p>
        </div>
      </div>
      <div class="detail-stack">
        <div class="detail-card">
          <h3>Source coverage</h3>
          <div class="sources">
            ${story.coverage.map(([name, angle, url]) => `
              <a href="${safeUrl(url)}" aria-label="${escapeHtml(name)} source link">
                <strong>${escapeHtml(name)}</strong>
                <span>${escapeHtml(angle)}</span>
              </a>
            `).join("")}
          </div>
        </div>
        <div class="detail-card">
          <h3>Timeline</h3>
          <div class="timeline">
            ${story.timeline.map(([time, event]) => `
              <div>
                <time>${escapeHtml(time)}</time>
                <span>${escapeHtml(event)}</span>
              </div>
            `).join("")}
          </div>
        </div>
        <div class="detail-card">
          <h3>Correction trail</h3>
          <p class="location-note">See an error or source concern? Use the public correction and grievance forms so the review is recorded.</p>
          <div class="detail-links">
            <a href="corrections.html">Request correction</a>
            <a href="grievance.html">File grievance</a>
            <a href="contact.html">Contact newsroom</a>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderStats() {
  const total = activeStories.length;
  const verified = activeStories.filter((story) => story.status === "Verified").length;
  const developing = activeStories.filter((story) => story.status === "Developing").length;
  const review = activeStories.filter((story) => story.status === "Review" || story.risk === "High").length;
  const sources = activeStories.reduce((sum, story) => sum + Number(story.sources || 0), 0);
  sourceUpdateCount.textContent = sources;
  clusterCount.textContent = total;
  reviewCount.textContent = review;
  verifiedPercent.textContent = total ? `${Math.round((verified / total) * 100)}%` : "0%";
  developingPercent.textContent = total ? `${Math.round((developing / total) * 100)}%` : "0%";
  reviewPercent.textContent = total ? `${Math.round((review / total) * 100)}%` : "0%";
}

function renderSourceMix() {
  const counts = new Map();
  activeStories.forEach((story) => {
    (story.coverage || []).forEach(([publisher]) => {
      counts.set(publisher, (counts.get(publisher) || 0) + 1);
    });
  });
  const topSources = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 8);
  if (!topSources.length) {
    sourceMix.innerHTML = "";
    return;
  }
  sourceMix.innerHTML = `
    <span>Source mix</span>
    <div>
      ${topSources.map(([publisher, count]) => `<small>${escapeHtml(publisher)} <strong>${escapeHtml(count)}</strong></small>`).join("")}
    </div>
  `;
}

function renderLocations() {
  if (!locationSelect || !locationChips) return;
  const current = locationSelect.value || "All";
  const localCounts = new Map();
  activeStories.forEach((story) => {
    const location = storyLocation(story);
    if (location && !["India", "Global"].includes(location)) {
      localCounts.set(location, (localCounts.get(location) || 0) + 1);
    }
  });
  const apiLocationNames = new Set(activeLocations.map((item) => item.location));
  const mergedLocations = [
    ...activeLocations.map((item) => ({
      location: item.location,
      count: localCounts.get(item.location) ?? Number(item.count || 0),
    })),
    ...[...localCounts.entries()]
      .filter(([location]) => !apiLocationNames.has(location))
      .map(([location, count]) => ({ location, count })),
  ].sort((a, b) => b.count - a.count || a.location.localeCompare(b.location));
  const liveLocations = mergedLocations.filter((item) => item.count > 0);
  const inactiveLocations = mergedLocations.filter((item) => item.count <= 0);
  const nextValue = current === "All" || liveLocations.some((item) => item.location === current) ? current : "All";

  locationSelect.innerHTML = `
    <option value="All">All locations (${activeStories.length})</option>
    ${liveLocations.map(({ location, count }) => `
      <option value="${escapeHtml(location)}">${escapeHtml(location)} (${escapeHtml(count)})</option>
    `).join("")}
    ${inactiveLocations.length ? `
      <optgroup label="No live clusters right now">
        ${inactiveLocations.map(({ location }) => `
          <option value="${escapeHtml(location)}" disabled>${escapeHtml(location)}</option>
        `).join("")}
      </optgroup>
    ` : ""}
  `;
  locationSelect.value = nextValue;

  locationChips.innerHTML = mergedLocations.filter((item) => item.count > 0).slice(0, 6).map(({ location, count }) => `
    <button type="button" data-location="${escapeHtml(location)}">
      ${escapeHtml(location)}
      <span>${escapeHtml(count)}</span>
    </button>
  `).join("");
}

function renderCompactList(container, items, emptyText) {
  if (!items.length) {
    container.innerHTML = `<div class="empty-state">${emptyText}</div>`;
    return;
  }
  container.innerHTML = items.slice(0, 4).map((story) => `
    <article>
      <span>${escapeHtml(story.topic)} - ${escapeHtml(story.sources)} sources</span>
      <strong>${escapeHtml(story.headline)}</strong>
    </article>
  `).join("");
}

function renderWorldList(items) {
  if (!items.length) {
    worldStories.innerHTML = '<div class="empty-state">No world clusters yet.</div>';
    worldSummary.textContent = "Run RSS ingestion to populate international clusters.";
    return;
  }
  worldSummary.textContent = `${items.length} live world clusters are available from ingested sources.`;
  worldStories.innerHTML = items.slice(0, 4).map((story) => `
    <div role="row">
      <span role="cell">${escapeHtml(story.topic)}</span>
      <strong role="cell">${escapeHtml(story.headline)}</strong>
    </div>
  `).join("");
}

function renderLiveSections() {
  renderStats();
  renderSourceMix();
  renderLocations();
  renderNavCounts();
  const explainers = explainerStoriesForFilter();
  explainerSection.hidden = explainers.length === 0;
  renderCompactList(
    indiaStories,
    activeStories.filter((story) => story.region === "India"),
    "No India clusters yet. Run RSS ingestion or add India feeds."
  );
  renderWorldList(activeStories.filter((story) => story.region === "Global" || story.topic === "World"));
  renderCompactList(
    businessStories,
    activeStories.filter((story) => story.topic === "Business"),
    "No business clusters yet."
  );
  renderCompactList(
    sportsStories,
    activeStories.filter((story) => story.topic === "Sports"),
    "No sports clusters yet."
  );
  renderCompactList(
    scienceTechStories,
    activeStories.filter((story) => story.topic === "Science" || story.topic === "Technology"),
    "No science or technology clusters yet."
  );
  renderCompactList(
    explainerStories,
    explainers.slice(0, 3),
    "No editor-written explainers yet."
  );
}

function renderNavCounts() {
  document.querySelectorAll(".nav-tab, .filter-pill").forEach((tab) => {
    const count = categoryCount(tab.dataset.filter);
    const countNode = tab.querySelector("span");
    if (countNode) countNode.textContent = count;
    if (tab.classList.contains("optional-tab")) {
      tab.hidden = count === 0;
    }
    tab.disabled = tab.dataset.filter !== "All" && count === 0;
    tab.classList.toggle("empty", tab.disabled);
  });
}

function setActiveFilter(filter) {
  document.querySelectorAll("[data-filter]").forEach((item) => {
    item.classList.toggle("active", item.dataset.filter === filter);
  });
  applyFilters();
  const target = document.querySelector("#breaking");
  if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
}

function applyFilters() {
  const active = document.querySelector("[data-filter].active")?.dataset.filter || "All";
  const selectedLocation = locationSelect?.value || "All";
  const query = searchInput.value.trim().toLowerCase();
  const filtered = activeStories.filter((story) => {
    const categoryMatch =
      active === "All" ||
      story.topic === active ||
      story.region === active ||
      (active === "World" && (story.region === "Global" || story.topic === "World")) ||
      (active === "Explainers" && explainerStoriesForFilter().some((item) => item.id === story.id));
    const locationMatch = selectedLocation === "All" || storyLocation(story) === selectedLocation;
    const text = `${story.headline} ${story.summary} ${story.topic} ${story.region} ${storyLocation(story)}`.toLowerCase();
    return categoryMatch && locationMatch && text.includes(query);
  });
  renderCards(filtered);
}

storyGrid.addEventListener("click", (event) => {
  const resetView = event.target.closest("#resetView");
  if (resetView) {
    if (locationSelect) locationSelect.value = "All";
    searchInput.value = "";
    setActiveFilter("All");
    return;
  }
  const button = event.target.closest("[data-story]");
  if (!button) return;
  const story = activeStories.find((item) => item.id === button.dataset.story);
  renderDetail(story);
  storyDetail.scrollIntoView({ behavior: "smooth", block: "start" });
});

filterButtons.forEach((button) => {
  button.addEventListener("click", () => {
    if (button.disabled) return;
    setActiveFilter(button.dataset.filter);
  });
});

primaryNav.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-filter]");
  if (!tab || tab.disabled) return;
  setActiveFilter(tab.dataset.filter);
});

trendsRail.addEventListener("click", (event) => {
  const trend = event.target.closest("[data-trend]");
  if (!trend) return;
  searchInput.value = trend.dataset.trend;
  setActiveFilter("All");
});

if (locationSelect) {
  locationSelect.addEventListener("change", applyFilters);
}

if (locationChips) {
  locationChips.addEventListener("click", (event) => {
    const chip = event.target.closest("[data-location]");
    if (!chip || !locationSelect) return;
    locationSelect.value = chip.dataset.location;
    applyFilters();
  });
}

searchInput.addEventListener("input", applyFilters);

function renderLoadMore() {
  let btn = document.querySelector("#loadMoreBtn");
  const remaining = totalStories - activeStories.length;
  if (remaining <= 0) {
    if (btn) btn.remove();
    return;
  }
  if (!btn) {
    btn = document.createElement("div");
    btn.id = "loadMoreBtn";
    btn.className = "load-more-wrap";
    btn.innerHTML = '<button type="button" class="load-more-btn"></button>';
    storyGrid.after(btn);
    btn.querySelector("button").addEventListener("click", async () => {
      storyOffset += PAGE_SIZE;
      await loadStories(true);
    });
  }
  btn.querySelector("button").textContent =
    `Load ${Math.min(remaining, PAGE_SIZE)} more stories (${remaining} remaining)`;
}

async function loadStories(append = false) {
  if (!append) storyOffset = 0;
  try {
    const response = await fetch(`/api/stories?limit=${PAGE_SIZE}&offset=${storyOffset}&ranking=balanced`);
    if (!response.ok) throw new Error("API unavailable");
    const payload = await response.json();
    if (Array.isArray(payload.stories)) {
      activeStories = append ? [...activeStories, ...payload.stories] : payload.stories;
      totalStories = payload.total ?? activeStories.length;
    }
  } catch {
    if (!append) activeStories = stories.slice();
    totalStories = activeStories.length;
  }
  if (!append) {
    renderCards();
    renderDetail(activeStories[0]);
    renderLiveSections();
  } else {
    applyFilters();
    renderLiveSections();
  }
  renderLoadMore();
}

async function loadTrends() {
  try {
    const response = await fetch("/api/trends");
    if (!response.ok) throw new Error("Trends unavailable");
    const payload = await response.json();
    if (Array.isArray(payload.trends)) activeTrends = payload.trends;
  } catch {
    activeTrends = [];
  }
  renderTrends();
}

async function loadLocations() {
  try {
    const response = await fetch("/api/locations");
    if (!response.ok) throw new Error("Locations unavailable");
    const payload = await response.json();
    if (Array.isArray(payload.locations) && payload.locations.length) {
      activeLocations = payload.locations;
      renderLocations();
    }
  } catch {
    activeLocations = [];
  }
}

loadStories();
loadTrends();
loadLocations();
