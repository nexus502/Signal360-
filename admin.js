const queueList = document.querySelector("#queueList");
const editorPanel = document.querySelector("#editorPanel");
const queueTotal = document.querySelector("#queueTotal");
const reviewTotal = document.querySelector("#reviewTotal");
const publishTotal = document.querySelector("#publishTotal");
const auditGrid = document.querySelector("#auditGrid");
const refreshAudit = document.querySelector("#refreshAudit");
const queueFilter = document.querySelector("#queueFilter");

const TOPICS = ["General", "India", "World", "Business", "Policy", "Technology", "Science", "Sports", "Alerts"];
const STATUSES = ["Developing", "Verified", "Review"];

let activeStories = stories.slice();
let selectedId = activeStories[0]?.id || "";
let adminToken = localStorage.getItem("signal360_admin_token") || "";
let duplicateSuggestions = [];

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

function riskClass(risk) {
  return risk === "High" ? "review" : risk === "Medium" ? "developing" : "";
}

function needsReview(story) {
  return story.risk === "High" || story.status === "Review" || /review/i.test(story.queue || "");
}

function filteredStories() {
  const filter = queueFilter?.value || "all";
  return activeStories.filter((story) => {
    if (filter === "needs-review") return needsReview(story);
    if (filter === "high-risk") return story.risk === "High";
    if (filter === "low-confidence") return ["single", "low", "medium"].includes(story.cluster_confidence);
    if (filter === "single-source") return Number(story.sources || 0) <= 1;
    if (filter === "possible-duplicate") return story.cluster_confidence === "medium";
    if (filter === "source-error") return false;
    return true;
  });
}

function renderStats() {
  queueTotal.textContent = activeStories.length;
  reviewTotal.textContent = activeStories.filter(needsReview).length;
  publishTotal.textContent = activeStories.filter((story) => story.queue === "Ready to publish").length;
}

function renderQueue() {
  const visibleStories = filteredStories();
  if (!visibleStories.length) {
    queueList.innerHTML = '<div class="empty-state">No stories match this filter.</div>';
    return;
  }
  queueList.innerHTML = visibleStories.map((story) => `
    <button class="queue-item ${story.id === selectedId ? "selected" : ""}" type="button" data-story="${escapeHtml(story.id)}">
      <span class="badge ${riskClass(story.risk)}">${escapeHtml(story.risk)} risk</span>
      <strong>${escapeHtml(story.headline)}</strong>
      <span>${escapeHtml(story.queue)} - ${escapeHtml(story.sources)} sources - ${escapeHtml(story.updated)}</span>
      <small>${escapeHtml(story.topic)} - ${escapeHtml(story.location)} - ${escapeHtml(story.cluster_confidence || "single")} confidence</small>
    </button>
  `).join("");
}

function optionList(values, selected) {
  return values.map((value) => `<option value="${escapeHtml(value)}" ${value === selected ? "selected" : ""}>${escapeHtml(value)}</option>`).join("");
}

function renderEditorPanel() {
  const story = activeStories.find((item) => item.id === selectedId);
  if (!story) {
    editorPanel.innerHTML = `
      <div class="editor-card auth-card">
        <h3>Admin token</h3>
        <p>Required for audit and persisted editorial actions when the local server is running.</p>
        <div class="auth-row">
          <input id="adminToken" type="password" value="${escapeHtml(adminToken)}" placeholder="SIGNAL360_ADMIN_TOKEN">
          <button type="button" id="saveToken">Save</button>
        </div>
      </div>
      <div class="editor-card">
        <h3>No story selected</h3>
        <p>Run ingestion to populate the newsroom queue with real source items.</p>
      </div>
    `;
    return;
  }
  const storySuggestions = duplicateSuggestions.filter(
    (item) => item.left_id === story.id || item.right_id === story.id
  );
  editorPanel.innerHTML = `
    <div class="editor-card auth-card">
      <h3>Admin token</h3>
      <div class="auth-row">
        <input id="adminToken" type="password" value="${escapeHtml(adminToken)}" placeholder="SIGNAL360_ADMIN_TOKEN">
        <button type="button" id="saveToken">Save</button>
      </div>
    </div>

    <div class="editor-card">
      <p class="kicker">${escapeHtml(story.topic)} - ${escapeHtml(story.location)}</p>
      <h2>${escapeHtml(story.headline)}</h2>
      <p>${escapeHtml(story.summary)}</p>
      <dl class="checklist">
        <div><dt>Why tagged this way</dt><dd>${escapeHtml(story.classification_reason || "No reason stored")}</dd></div>
        <div><dt>Story quality</dt><dd>${escapeHtml(story.story_quality_score ?? 50)} / 100</dd></div>
        <div><dt>Quality reason</dt><dd>${escapeHtml(story.story_quality_reason || "Not calculated")}</dd></div>
        <div><dt>Cluster confidence</dt><dd>${escapeHtml(story.cluster_confidence || "single")}</dd></div>
        <div><dt>Credibility</dt><dd>${escapeHtml(story.credibility)}</dd></div>
      </dl>
      <div class="admin-actions" role="group" aria-label="Editorial actions">
        <button type="button" data-decision="Approve">Approve</button>
        <button type="button" data-decision="Request edit">Request edit</button>
        <button type="button" data-decision="Mark developing">Mark developing</button>
        <button type="button" data-decision="Legal review">Legal review</button>
      </div>
    </div>

    <div class="editor-card">
      <h3>Editable metadata</h3>
      <div class="metadata-grid">
        <label>Topic<select id="metaTopic">${optionList(TOPICS, story.topic)}</select></label>
        <label>Status<select id="metaStatus">${optionList(STATUSES, story.status)}</select></label>
        <label>Location<input id="metaLocation" value="${escapeHtml(story.location)}"></label>
      </div>
      <label>Editor note<textarea id="metaEditorNote">${escapeHtml(story.editor_note || "")}</textarea></label>
      <label>Correction note<textarea id="metaCorrectionNote">${escapeHtml(story.correction_note || "")}</textarea></label>
      <div class="admin-actions">
        <button type="button" data-admin-action="save-metadata">Save metadata</button>
        <button type="button" data-admin-action="mark-low-value">Mark low-value</button>
      </div>
    </div>

    <div class="editor-card">
      <h3>Source comparison</h3>
      <div class="sources">
        ${story.coverage.map(([name, angle, url, id, sourceHeadline, snippet]) => `
          <div class="source-card">
            <a href="${safeUrl(url)}" target="_blank" rel="noopener">
              <strong>${escapeHtml(name)}</strong>
              <span>${escapeHtml(sourceHeadline || angle)}</span>
              <small>${escapeHtml(snippet || angle)}</small>
            </a>
            <button type="button" data-admin-action="split-source" data-source-id="${escapeHtml(id)}">Split source</button>
          </div>
        `).join("")}
      </div>
    </div>

    <div class="editor-card">
      <h3>Cluster controls</h3>
      <div class="auth-row">
        <input id="mergeTarget" placeholder="Target story id">
        <button type="button" data-admin-action="merge-story">Merge</button>
      </div>
      ${storySuggestions.length ? `
        <div class="suggested-duplicates">
          ${storySuggestions.map((item) => {
            const targetId = item.left_id === story.id ? item.right_id : item.left_id;
            const headline = item.left_id === story.id ? item.right : item.left;
            return `
              <div class="duplicate-suggestion">
                <span>${escapeHtml(item.confidence)} match</span>
                <strong>${escapeHtml(headline)}</strong>
                <button type="button" data-admin-action="suggested-merge" data-target-story="${escapeHtml(targetId)}">Merge into this</button>
              </div>
            `;
          }).join("")}
        </div>
      ` : '<p class="muted-note">No duplicate suggestions for this cluster.</p>'}
    </div>
  `;
}

function renderAudit(payload) {
  const quality = payload.quality || {};
  duplicateSuggestions = payload.duplicate_suggestions || [];
  const sections = [
    ["Refresh history", payload.refresh_runs || [], (item) => `${item.status} - score ${item.quality_score} - ${item.finished_at}`],
    ["Quality gates", quality.gates ? Object.entries(quality.gates) : [], ([key, value]) => `${key}: ${value ? "pass" : "fail"}`],
    ["Duplicate suggestions", duplicateSuggestions, (item) => `${item.confidence} - ${item.left} <> ${item.right}`],
    ["Source registry", payload.sources || [], (item) => `${item.status} - ${item.publisher} - ${item.default_topic} - score ${item.reliability_score}`],
    ["Correction requests", payload.corrections || [], (item) => `${item.status} - ${item.issue}`],
    ["Grievances", payload.grievances || [], (item) => `${item.status} - ${item.request_type} - ${item.details}`],
    ["Editorial reviews", payload.reviews || [], (item) => `${item.decision} - ${item.story_id} - ${item.notes}`],
    ["Source health", payload.source_health || [], (item) => `${item.status} - ${item.url} - ${item.http_status || item.error}`],
  ];
  auditGrid.innerHTML = sections.map(([title, items, formatter]) => `
    <article class="audit-card">
      <h3>${escapeHtml(title)}</h3>
      ${items.length ? items.slice(0, title === "Source registry" ? 10 : 6).map((item) => `
        <div class="audit-row">
          <strong>${escapeHtml(item.id || "")}</strong>
          <span>${escapeHtml(formatter(item))}</span>
          ${title === "Source registry" ? `
            <button type="button" data-source-status="${item.status === "ACTIVE" ? "PAUSED" : "ACTIVE"}" data-source-url="${escapeHtml(item.url)}">
              ${item.status === "ACTIVE" ? "Pause" : "Resume"}
            </button>
          ` : ""}
        </div>
      `).join("") : '<p>No records yet.</p>'}
    </article>
  `).join("");
}

async function loadAudit() {
  try {
    const response = await fetch("/api/admin/audit", {
      headers: { "Authorization": `Bearer ${adminToken}` },
    });
    if (!response.ok) throw new Error("Audit unavailable");
    renderAudit(await response.json());
  } catch {
    renderAudit({ corrections: [], grievances: [], reviews: [], source_health: [], refresh_runs: [] });
  }
}

async function postAdmin(path, body) {
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Authorization": `Bearer ${adminToken}`,
    },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw new Error((await response.json()).error || "Action failed");
  return response.json();
}

function replaceStory(story) {
  activeStories = activeStories.filter((item) => item.id !== selectedId);
  if (story?.id) activeStories.unshift(story);
  selectedId = story?.id || activeStories[0]?.id || "";
}

queueList.addEventListener("click", (event) => {
  const item = event.target.closest("[data-story]");
  if (!item) return;
  selectedId = item.dataset.story;
  renderQueue();
  renderEditorPanel();
});

editorPanel.addEventListener("click", async (event) => {
  const saveToken = event.target.closest("#saveToken");
  if (saveToken) {
    adminToken = document.querySelector("#adminToken").value.trim();
    localStorage.setItem("signal360_admin_token", adminToken);
    loadAudit();
    return;
  }

  const decision = event.target.closest("[data-decision]");
  const adminAction = event.target.closest("[data-admin-action]");
  if (!decision && !adminAction) return;

  try {
    if (decision) {
      const payload = await postAdmin(`/api/admin/stories/${selectedId}/review`, {
        decision: decision.dataset.decision,
        notes: document.querySelector("#metaEditorNote")?.value || "",
      });
      activeStories = activeStories.map((story) => story.id === selectedId ? payload.story : story);
    }
    if (adminAction?.dataset.adminAction === "save-metadata") {
      const payload = await postAdmin(`/api/admin/stories/${selectedId}/metadata`, {
        topic: document.querySelector("#metaTopic").value,
        status: document.querySelector("#metaStatus").value,
        location: document.querySelector("#metaLocation").value,
        editor_note: document.querySelector("#metaEditorNote").value,
        correction_note: document.querySelector("#metaCorrectionNote").value,
      });
      activeStories = activeStories.map((story) => story.id === selectedId ? payload.story : story);
    }
    if (adminAction?.dataset.adminAction === "mark-low-value") {
      await postAdmin(`/api/admin/stories/${selectedId}/low-value`, {
        notes: document.querySelector("#metaEditorNote")?.value || "Removed from public feed",
      });
      activeStories = activeStories.filter((story) => story.id !== selectedId);
      selectedId = activeStories[0]?.id || "";
    }
    if (adminAction?.dataset.adminAction === "merge-story") {
      const payload = await postAdmin(`/api/admin/stories/${selectedId}/merge`, {
        target_story_id: document.querySelector("#mergeTarget").value.trim(),
        notes: document.querySelector("#metaEditorNote")?.value || "",
      });
      replaceStory(payload.story);
    }
    if (adminAction?.dataset.adminAction === "suggested-merge") {
      const payload = await postAdmin(`/api/admin/stories/${selectedId}/merge`, {
        target_story_id: adminAction.dataset.targetStory,
        notes: document.querySelector("#metaEditorNote")?.value || "Merged from duplicate suggestion",
      });
      replaceStory(payload.story);
    }
    if (adminAction?.dataset.adminAction === "split-source") {
      const payload = await postAdmin(`/api/admin/stories/${selectedId}/split-source`, {
        source_item_id: adminAction.dataset.sourceId,
        notes: document.querySelector("#metaEditorNote")?.value || "",
      });
      activeStories.unshift(payload.story);
      selectedId = payload.story.id;
    }
  } catch (error) {
    alert(error.message || "Admin action failed");
  }
  renderStats();
  renderQueue();
  renderEditorPanel();
  loadAudit();
});

queueFilter?.addEventListener("change", () => {
  if (!filteredStories().some((story) => story.id === selectedId)) {
    selectedId = filteredStories()[0]?.id || activeStories[0]?.id || "";
  }
  renderQueue();
  renderEditorPanel();
});

refreshAudit.addEventListener("click", loadAudit);

auditGrid.addEventListener("click", async (event) => {
  const sourceAction = event.target.closest("[data-source-status]");
  if (!sourceAction) return;
  try {
    await postAdmin("/api/admin/sources/status", {
      url: sourceAction.dataset.sourceUrl,
      status: sourceAction.dataset.sourceStatus,
    });
    loadAudit();
  } catch (error) {
    alert(error.message || "Source update failed");
  }
});

async function loadAdminStories() {
  try {
    const response = await fetch("/api/stories?limit=650&ranking=quality");
    if (!response.ok) throw new Error("API unavailable");
    const payload = await response.json();
    if (Array.isArray(payload.stories)) {
      activeStories = payload.stories;
      selectedId = activeStories[0]?.id || "";
    }
  } catch {
    activeStories = stories.slice();
  }
  renderStats();
  renderQueue();
  renderEditorPanel();
  loadAudit();
}

loadAdminStories();
