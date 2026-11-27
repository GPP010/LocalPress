const state = {
  action: "compress",
  sourceType: null, // "token" | "path" | "bundle"
  token: null,
  tokens: [],
  bundleName: "paquete_localpress",
  path: null,
  analysis: null,
  pollTimer: null,
  history: [],
};

const $ = (id) => document.getElementById(id);

function humanBytes(n) {
  if (n === null || n === undefined) return "-";
  let val = Number(n);
  const sign = val < 0 ? "-" : "";
  val = Math.abs(val);
  const units = ["B", "KB", "MB", "GB", "TB"];
  let idx = 0;
  while (val >= 1024 && idx < units.length - 1) {
    val /= 1024;
    idx++;
  }
  return idx === 0 ? `${sign}${Math.round(val)} B` : `${sign}${val.toFixed(2)} ${units[idx]}`;
}

function showError(msg) {
  const banner = $("errorBanner");
  if (!msg) {
    banner.classList.add("hidden");
    banner.textContent = "";
    return;
  }
  banner.textContent = msg;
  banner.classList.remove("hidden");
}

async function loadCapabilities() {
  try {
    const res = await fetch("/api/capabilities");
    const data = await res.json();
    const caps = data.capabilities || {};
    const names = [
      ["xz", "XZ/LZMA2"],
      ["zstd", "Zstd"],
      ["brotli", "Brotli"],
      ["ffmpeg", "FFmpeg"],
      ["avif", "AVIF"],
      ["cwebp", "WebP"],
    ];
    $("capsPills").innerHTML = names
      .map(([k, label]) => `<span class="pill ${caps[k] ? "ok" : ""}">${label} ${caps[k] ? "✓" : "✕"}</span>`)
      .join("");
  } catch {
    $("capsPills").innerHTML = `<span class="pill">LocalPress listo</span>`;
  }
}

function setAction(action) {
  state.action = action;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.action === action);
  });
  $("compressControls").classList.toggle("hidden", action !== "compress");
  $("decompressControls").classList.toggle("hidden", action !== "decompress");
  $("dropTitle").textContent =
    action === "compress" ? "Arrastra uno o varios archivos aquí" : "Arrastra un archivo .lpress aquí";
  updateButtons();
}

function updateButtons() {
  const ready = Boolean(state.sourceType);
  $("btnStartCompress").disabled = !ready;
  $("btnStartDecompress").disabled = !ready || state.sourceType === "bundle";
}

function renderAnalysis(analysis) {
  state.analysis = analysis;
  $("analysisBox").classList.remove("hidden");
  $("anaCategory").textContent = analysis.category;
  $("anaName").textContent = analysis.name;
  $("anaLocation").textContent =
    state.sourceType === "path"
      ? analysis.path
      : state.sourceType === "bundle"
      ? "Paquete sólido en memoria de sesión"
      : "Archivo cargado en sesión";
  $("anaSize").textContent = humanBytes(analysis.size_bytes);
  $("anaItems").textContent = `${analysis.item_count} elemento(s)`;

  const showEntropy = !analysis.is_dir;
  $("entropyRow").classList.toggle("hidden", !showEntropy);
  if (showEntropy) {
    $("anaEntropy").textContent = Number(analysis.entropy).toFixed(2);
    $("entropyMeter").style.width = `${Math.min(100, (analysis.entropy / 8.0) * 100)}%`;
  }
  $("anaCompLabel").textContent = analysis.compressibility_label;
  $("anaReason").textContent = analysis.recommendation_reason;

  if (analysis.category === "lpress_archive" && analysis.lpress_info) {
    setAction("decompress");
    const info = analysis.lpress_info;
    $("lpressPreview").classList.remove("hidden");
    $("lpressPreview").innerHTML = `
      <strong>Contenido:</strong> ${info.name} (${info.is_dir ? "Carpeta" : "Archivo"})<br>
      <strong>Motor usado:</strong> ${info.engine} ${info.preprocessors?.length ? "+ " + info.preprocessors.join("+") : ""}<br>
      <strong>Original:</strong> ${humanBytes(info.original_size)} → <strong>Archivo:</strong> ${humanBytes(info.archive_size)} (Ahorro ${info.saved_percent}%)
    `;
  } else {
    $("lpressPreview").classList.add("hidden");
    if (analysis.recommended_mode === "media" && state.sourceType !== "bundle") {
      selectStrategy("media");
    } else {
      selectStrategy("lossless");
    }
  }
  updateButtons();
}

function selectStrategy(val) {
  const radio = document.querySelector(`input[name="strategy"][value="${val}"]`);
  if (radio) radio.checked = true;
  $("optLosslessCard").classList.toggle("selected", val === "lossless");
  $("optMediaCard").classList.toggle("selected", val === "media");
  $("losslessPanel").classList.toggle("hidden", val !== "lossless");
  $("mediaPanel").classList.toggle("hidden", val !== "media");
}

async function uploadFilesAndAnalyze(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;

  showError("");
  $("resultsCard").classList.add("hidden");
  $("progressArea").classList.remove("hidden");

  try {
    if (files.length === 1) {
      const file = files[0];
      $("progressMsg").textContent = `Cargando ${file.name}...`;
      $("progressPct").textContent = "20%";
      $("progressBar").style.width = "20%";

      const res = await fetch("/api/analyze/upload", {
        method: "POST",
        headers: { "X-Filename": encodeURIComponent(file.name) },
        body: file,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Error al subir el archivo");
      state.sourceType = "token";
      state.token = data.token;
      state.tokens = [];
      state.path = null;
      $("progressArea").classList.add("hidden");
      renderAnalysis(data.analysis);
      return;
    }

    // Múltiples archivos -> paquete sólido .lpress
    const tokens = [];
    let totalSize = 0;
    for (let i = 0; i < files.length; i++) {
      const f = files[i];
      const pct = Math.round(((i + 1) / files.length) * 90);
      $("progressMsg").textContent = `Subiendo (${i + 1}/${files.length}): ${f.name}...`;
      $("progressPct").textContent = `${pct}%`;
      $("progressBar").style.width = `${pct}%`;

      const res = await fetch("/api/analyze/upload", {
        method: "POST",
        headers: { "X-Filename": encodeURIComponent(f.name) },
        body: f,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || `Error subiendo ${f.name}`);
      tokens.push(data.token);
      totalSize += f.size;
    }

    state.sourceType = "bundle";
    state.tokens = tokens;
    state.token = null;
    state.path = null;
    state.bundleName = `lote_${files.length}_archivos`;
    $("progressArea").classList.add("hidden");
    setAction("compress");
    renderAnalysis({
      name: `${files.length} archivos seleccionados`,
      path: files.map((f) => f.name).join(", "),
      is_dir: true,
      size_bytes: totalSize,
      item_count: files.length,
      category: "solid_bundle",
      entropy: 0,
      compressibility_label: "Paquete sólido multi-archivo (.lpress)",
      recommended_mode: "lossless",
      recommendation_reason:
        "Todos los archivos se agruparán por extensión en un único flujo sólido TAR + LZMA2/Zstd/Brotli para máxima compresión cruzada.",
    });
  } catch (err) {
    $("progressArea").classList.add("hidden");
    showError(err.message);
  }
}

async function analyzeLocalPath(pathStr) {
  if (!pathStr.trim()) return;
  showError("");
  $("resultsCard").classList.add("hidden");
  try {
    const res = await fetch("/api/analyze/path", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path: pathStr.trim() }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "No se pudo analizar la ruta");
    state.sourceType = "path";
    state.path = data.path;
    state.token = null;
    state.tokens = [];
    $("pathInput").value = data.path;
    renderAnalysis(data);
  } catch (err) {
    showError(err.message);
  }
}

async function pickFinder(kind) {
  showError("");
  try {
    const res = await fetch(`/api/pick?kind=${kind}`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Selector nativo no disponible");
    if (!data.cancelled && data.path) {
      await analyzeLocalPath(data.path);
    }
  } catch (err) {
    showError(err.message);
  }
}

function recordHistory(job) {
  if (job.kind !== "compress" || !job.result) return;
  const r = job.result;
  const savedBytes = Math.max(0, (r.original_size || 0) - (r.compressed_size || 0));
  state.history.unshift({
    name: job.download_name || r.output_path,
    engine: r.winning_engine || r.codec_used || "-",
    orig: r.original_size || 0,
    final: r.compressed_size || 0,
    pct: Number(r.saved_percent || 0),
    savedBytes,
  });

  $("historyCard").classList.remove("hidden");
  const totalSaved = state.history.reduce((acc, item) => acc + item.savedBytes, 0);
  $("historySummary").textContent = `${state.history.length} archivo(s) comprimido(s) en esta sesión`;
  $("historyTotalSaved").textContent = `${humanBytes(totalSaved)} ahorrados`;
  $("historyBody").innerHTML = state.history
    .map(
      (item) => `
      <tr>
        <td class="mono small">${item.name}</td>
        <td>${item.engine}</td>
        <td>${humanBytes(item.orig)} → ${humanBytes(item.final)}</td>
        <td><strong>${item.pct.toFixed(2)}%</strong></td>
      </tr>
    `
    )
    .join("");
}

function renderResult(job) {
  const res = job.result;
  $("resultsCard").classList.remove("hidden");
  $("btnDownload").href = `/api/jobs/${job.job_id}/download`;
  $("btnDownload").classList.toggle("hidden", !job.download_ready);

  if (job.kind === "decompress") {
    $("resBadge").textContent = "DESCOMPRESIÓN SHA-256 OK";
    $("resHeadline").textContent = "Archivo restaurado bit a bit";
    $("resOutputPath").textContent = res.output_path;
    $("statOrig").textContent = humanBytes(res.restored_size);
    $("statFinal").textContent = humanBytes(res.restored_size);
    $("statSaved").textContent = "Verificado ✓";
    $("statRatio").textContent = `${res.engine} · ${res.duration_seconds}s`;
    $("shaBar").classList.remove("hidden");
    $("resSha").textContent = res.sha256;
    $("raceSection").classList.add("hidden");
    return;
  }

  recordHistory(job);

  const saved = Number(res.saved_percent || 0);
  $("resBadge").textContent = res.winning_engine ? "SIN PÉRDIDA (.LPRESS)" : `MEDIA (${res.codec_used})`;
  $("resHeadline").textContent =
    saved >= 0 ? `Reducido un ${saved.toFixed(2)}%` : `Completado (sin reducción posible)`;
  $("resOutputPath").textContent = res.output_path;
  $("statOrig").textContent = humanBytes(res.original_size);
  $("statFinal").textContent = humanBytes(res.compressed_size);
  $("statSaved").textContent = `${saved.toFixed(2)}%`;
  $("statRatio").textContent = `${res.ratio}x · ${res.duration_seconds}s`;

  if (res.sha256) {
    $("shaBar").classList.remove("hidden");
    $("resSha").textContent = res.sha256;
  } else {
    $("shaBar").classList.add("hidden");
  }

  if (Array.isArray(res.candidates) && res.candidates.length > 0) {
    $("raceSection").classList.remove("hidden");
    $("raceBody").innerHTML = res.candidates
      .map((c, idx) => {
        const isWin = idx === 0 && c.status === "ok";
        const pct =
          res.original_size > 0
            ? ((1 - c.size_bytes / res.original_size) * 100).toFixed(2) + "%"
            : "0%";
        return `
          <tr class="${isWin ? "winner" : ""}">
            <td>${isWin ? "★ " : ""}${c.label}</td>
            <td>${c.status === "ok" ? humanBytes(c.size_bytes) : "Error"}</td>
            <td>${c.status === "ok" ? pct : "-"}</td>
            <td>${c.duration_ms} ms</td>
          </tr>
        `;
      })
      .join("");
  } else {
    $("raceSection").classList.add("hidden");
  }
}

async function pollJob(jobId) {
  if (state.pollTimer) clearInterval(state.pollTimer);
  const check = async () => {
    try {
      const res = await fetch(`/api/jobs/${jobId}`);
      const job = await res.json();
      $("progressMsg").textContent = job.message || "Procesando...";
      $("progressPct").textContent = `${job.progress || 0}%`;
      $("progressBar").style.width = `${job.progress || 0}%`;

      if (job.status === "done") {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        updateButtons();
        renderResult(job);
      } else if (job.status === "error") {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        updateButtons();
        showError(job.error || "Error durante el proceso.");
      }
    } catch (err) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
      updateButtons();
      showError(err.message);
    }
  };
  await check();
  state.pollTimer = setInterval(check, 400);
}

async function startJob(kind) {
  showError("");
  $("resultsCard").classList.add("hidden");
  $("progressArea").classList.remove("hidden");
  $("progressMsg").textContent = "Iniciando motor...";
  $("progressPct").textContent = "3%";
  $("progressBar").style.width = "3%";
  $("btnStartCompress").disabled = true;
  $("btnStartDecompress").disabled = true;

  const endpoint = kind === "compress" ? "/api/compress" : "/api/decompress";
  const strategy =
    state.sourceType === "bundle"
      ? "lossless"
      : document.querySelector('input[name="strategy"]:checked')?.value || "lossless";

  const payload =
    kind === "compress"
      ? {
          source_type: state.sourceType,
          path: state.path,
          token: state.token,
          tokens: state.sourceType === "bundle" ? state.tokens : null,
          bundle_name: state.bundleName,
          strategy,
          lossless_mode: $("losslessMode").value,
          media_preset: $("mediaPreset").value,
          media_format: $("mediaFormat").value,
        }
      : {
          source_type: state.sourceType,
          path: state.path,
          token: state.token,
        };

  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "No se pudo iniciar el trabajo");
    await pollJob(data.job_id);
  } catch (err) {
    updateButtons();
    showError(err.message);
  }
}

document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => setAction(btn.dataset.action));
});

document.querySelectorAll('input[name="strategy"]').forEach((radio) => {
  radio.addEventListener("change", (e) => selectStrategy(e.target.value));
});

$("btnBrowserFile").addEventListener("click", () => $("fileInput").click());
$("fileInput").addEventListener("change", (e) => {
  if (e.target.files?.length) uploadFilesAndAnalyze(e.target.files);
});

$("btnFinderFile").addEventListener("click", () => pickFinder("file"));
$("btnFinderFolder").addEventListener("click", () => pickFinder("folder"));
$("btnAnalyzePath").addEventListener("click", () => analyzeLocalPath($("pathInput").value));
$("pathInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") analyzeLocalPath($("pathInput").value);
});

const dz = $("dropzone");
dz.addEventListener("dragover", (e) => {
  e.preventDefault();
  dz.classList.add("dragover");
});
dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
dz.addEventListener("drop", (e) => {
  e.preventDefault();
  dz.classList.remove("dragover");
  if (e.dataTransfer?.files?.length) uploadFilesAndAnalyze(e.dataTransfer.files);
});

$("btnStartCompress").addEventListener("click", () => startJob("compress"));
$("btnStartDecompress").addEventListener("click", () => startJob("decompress"));

document.addEventListener("keydown", (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && state.sourceType) {
    if (state.action === "compress" && !$("btnStartCompress").disabled) {
      startJob("compress");
    } else if (state.action === "decompress" && !$("btnStartDecompress").disabled) {
      startJob("decompress");
    }
  }
});

loadCapabilities();
