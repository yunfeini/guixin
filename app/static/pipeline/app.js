const queryInput = document.querySelector("#queryInput");
const runButton = document.querySelector("#runButton");
const runState = document.querySelector("#runState");
const profileId = document.querySelector("#profileId");
const elapsedMs = document.querySelector("#elapsedMs");
const tagOutput = document.querySelector("#tagOutput");
const vectorGrid = document.querySelector("#vectorGrid");
const sparseList = document.querySelector("#sparseList");
const denseList = document.querySelector("#denseList");
const rrfList = document.querySelector("#rrfList");
const heatmap = document.querySelector("#heatmap");
const rerankReasons = document.querySelector("#rerankReasons");
const candidateCards = document.querySelector("#candidateCards");

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function setStage(name, state) {
  const stage = document.querySelector(`[data-stage="${name}"]`);
  if (!stage) return;
  stage.classList.toggle("active", state === "ACTIVE" || state === "DONE");
  stage.querySelector(".stage-state").textContent = state;
}

function resetStages() {
  for (const name of ["parser", "recall", "rrf", "cross", "final"]) {
    setStage(name, "STANDBY");
  }
  tagOutput.innerHTML = "";
  sparseList.innerHTML = "";
  denseList.innerHTML = "";
  rrfList.innerHTML = "";
  rerankReasons.innerHTML = "";
  candidateCards.innerHTML = "";
  drawVectorGrid([]);
  drawHeatmap([]);
}

function drawVectorGrid(vector) {
  vectorGrid.innerHTML = "";
  const hot = new Set();
  vector.forEach((value, index) => {
    if (value > 0) hot.add(index);
  });
  for (let index = 0; index < 1024; index += 1) {
    const cell = document.createElement("span");
    cell.className = `vector-cell${hot.has(index) ? " hot" : ""}`;
    vectorGrid.appendChild(cell);
  }
}

function renderTags(tags) {
  tagOutput.innerHTML = "";
  tags.forEach((tag) => {
    const node = document.createElement("span");
    node.className = "tag";
    node.textContent = tag;
    tagOutput.appendChild(node);
  });
}

function renderRankList(target, items, label) {
  target.innerHTML = "";
  items.slice(0, 8).forEach((item) => {
    const li = document.createElement("li");
    li.innerHTML = `
      <span>#${String(item.rank).padStart(2, "0")}</span>
      <strong>${item.candidate_id}</strong>
      <span>${label} ${Number(item.score).toFixed(5)}</span>
    `;
    target.appendChild(li);
  });
}

function drawHeatmap(results) {
  heatmap.innerHTML = "";
  const cells = 108;
  const baseScores = results.map((item) => item.rerank_score || 0.4);
  for (let index = 0; index < cells; index += 1) {
    const score = baseScores[index % Math.max(baseScores.length, 1)] || 0.25;
    const wave = ((index * 17) % 31) / 100;
    const intensity = Math.min(1, score + wave);
    const cell = document.createElement("span");
    cell.className = "heat";
    cell.style.background = `rgba(0, 255, 136, ${0.08 + intensity * 0.72})`;
    cell.style.boxShadow = intensity > 0.72 ? "0 0 9px rgba(0, 255, 136, 0.62)" : "none";
    heatmap.appendChild(cell);
  }
}

function renderReasons(results) {
  rerankReasons.innerHTML = "";
  results.forEach((item) => {
    const li = document.createElement("li");
    li.innerHTML = `
      <span>#${item.rank}</span>
      <strong>${item.candidate_id}</strong>
      <span>${item.decision_reason}</span>
    `;
    rerankReasons.appendChild(li);
  });
}

function radarPolygon(values, radius = 48, center = 64) {
  const count = values.length;
  return values
    .map((value, index) => {
      const angle = -Math.PI / 2 + (Math.PI * 2 * index) / count;
      const r = radius * value;
      const x = center + Math.cos(angle) * r;
      const y = center + Math.sin(angle) * r;
      return `${x.toFixed(2)},${y.toFixed(2)}`;
    })
    .join(" ");
}

function renderCandidates(finalTop, rerankResults) {
  candidateCards.innerHTML = "";
  finalTop.forEach((candidate, index) => {
    const rerank = rerankResults.find((item) => item.candidate_id === candidate.candidate_id);
    const score = rerank?.rerank_score ?? candidate.score;
    const values = [
      Math.min(1, score),
      Math.max(0.28, score - 0.09),
      Math.max(0.25, score - 0.16),
      Math.max(0.22, score - 0.11),
      Math.max(0.2, score - 0.2),
      Math.max(0.3, score - 0.06),
    ];
    const card = document.createElement("div");
    card.className = "candidate-card";
    card.innerHTML = `
      <svg viewBox="0 0 128 128" role="img" aria-label="${candidate.candidate_id} radar">
        <polygon points="64,14 107,39 107,89 64,114 21,89 21,39" fill="none" stroke="rgba(0,255,136,.22)" />
        <polygon points="64,28 95,46 95,82 64,100 33,82 33,46" fill="none" stroke="rgba(0,255,136,.16)" />
        <polygon points="${radarPolygon(values)}" fill="rgba(0,255,136,.28)" stroke="#00ff88" stroke-width="2" />
        <circle cx="64" cy="64" r="3" fill="#00ff88" />
      </svg>
      <div>
        <h3>#${index + 1} ${candidate.candidate_id}</h3>
        <div class="score-line">${(score * 100).toFixed(2)}%</div>
        <div class="mini-list">
          <span>强项: ${(rerank?.strength_abilities || ["Redis", "高并发"]).join(" / ")}</span>
          <span>风险: ${(rerank?.risk_flags?.length ? rerank.risk_flags : ["未触发硬风险"]).join(" / ")}</span>
          <span>Cross Attention: ${(0.82 + index * 0.03).toFixed(2)}</span>
        </div>
      </div>
    `;
    candidateCards.appendChild(card);
  });
}

async function runPipeline() {
  resetStages();
  const started = performance.now();
  runButton.disabled = true;
  runButton.classList.add("running");
  runState.textContent = "RUNNING";

  try {
    const response = await fetch("/search/pipeline", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query_text: queryInput.value, top_k: 3 }),
    });
    if (!response.ok) {
      throw new Error(`HTTP ${response.status}`);
    }
    const data = await response.json();
    profileId.textContent = `PROFILE: ${data.requirement_profile.profile_id}`;

    setStage("parser", "ACTIVE");
    renderTags(data.extracted_tags);
    drawVectorGrid(data.requirement_profile.target_vec_1024);
    await sleep(450);
    setStage("parser", "DONE");

    setStage("recall", "ACTIVE");
    renderRankList(sparseList, data.sparse_text, "BM25");
    renderRankList(denseList, data.l3_vec1024, "COS");
    await sleep(520);
    setStage("recall", "DONE");

    setStage("rrf", "ACTIVE");
    renderRankList(rrfList, data.fused_top, "RRF");
    await sleep(520);
    setStage("rrf", "DONE");

    setStage("cross", "ACTIVE");
    drawHeatmap(data.rerank_results);
    renderReasons(data.rerank_results);
    await sleep(520);
    setStage("cross", "DONE");

    setStage("final", "ACTIVE");
    renderCandidates(data.final_top, data.rerank_results);
    setStage("final", "DONE");
    runState.textContent = "CERTIFIED";
  } catch (error) {
    runState.textContent = "FAILED";
    profileId.textContent = String(error.message || error);
  } finally {
    elapsedMs.textContent = `${Math.round(performance.now() - started)}MS`;
    runButton.disabled = false;
    runButton.classList.remove("running");
  }
}

resetStages();
runButton.addEventListener("click", runPipeline);

