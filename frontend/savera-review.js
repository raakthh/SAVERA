/* SAVERA — Store review bersama (viewer, kartu temuan, biaya, keputusan membaca draft yang SAMA).
   Muat SETELAH savera-v2.js. Draft = salinan assessment.review per sesi; disimpan permanen ke assessment saat keputusan.
   Biaya otomatis memakai matchPricing() global dari app.js (tidak diubah). */
(function () {
  const V = window.SAVERA_V2, A = window.SAVERA_ASSESSMENT, D = window.SAVERA_DEMO;
  if (!V || !A || !A.buildWorking) return;
  const clone = (x) => JSON.parse(JSON.stringify(x ?? null));
  const drafts = () => (state.rv = state.rv || {});

  const assessmentOf = (srOrA) => { if (!srOrA || !A.byId) return null; const a = A.byId(srOrA.assessment_id); return a === srOrA ? a : A.forSR(srOrA); };
  const srOf = (a) => V.W.sr.find((s) => s.assessment_id === a.assessment_id) || null;
  /* SR boleh diedit bila belum diputuskan (Approved/Rejected) dan status masih tahap assessment */
  const editable = (a) => { const s = srOf(a), dec = a.decision && a.decision.status; return !!s && A.canDecide(s.request_status, "approve") && dec !== "approved" && dec !== "rejected"; };
  function draft(a) { const d = drafts(); if (!d[a.assessment_id]) d[a.assessment_id] = Object.assign(A.emptyReview(), clone(a.review) || {}); return d[a.assessment_id]; }
  /* matchPricing() asli + penerjemah kosakata UI → kunci kamus app.js (savera-cv-adapter.js) */
  const aliasDicts = () => ({ part: typeof PART_ALIASES !== "undefined" ? PART_ALIASES : null, damage: typeof DAMAGE_ALIASES !== "undefined" ? DAMAGE_ALIASES : null });
  const engine = () => (typeof matchPricing !== "function" ? null : window.SAVERA_CV && SAVERA_CV.pricingMatcher ? SAVERA_CV.pricingMatcher(matchPricing, aliasDicts()) : matchPricing);
  const ctx = (a) => ({ match: engine(), vehicle: a.vehicle, spareparts: (D && D.spareparts) || [], inventory: V.W.inv || [] });
  /* working: dari draft bila masih bisa diedit, dari review tersimpan bila sudah diputuskan */
  const working = (a) => A.buildWorking(a, editable(a) ? draft(a) : a.review, ctx(a));
  const discard = (a) => { delete drafts()[a.assessment_id]; };
  const commit = (a) => { a.review = clone(draft(a)); discard(a); };

  /* opsi pilihan = kosakata UI dari data (nilai CV_LABEL_MAP + kunci PRICING_KEY + area/jenis kerusakan di SR + vehicle_part sparepart) — tanpa daftar ketikan tangan */
  const vocab = (kind) => {
    const C = window.SAVERA_CV || {}, sr = (V.W && V.W.sr) || [], bad = (x) => !x || x === "–" || x === "-";
    const vals = [...Object.values((C.CV_LABEL_MAP && C.CV_LABEL_MAP[kind]) || {}), ...Object.keys((C.PRICING_KEY && C.PRICING_KEY[kind]) || {}),
      ...sr.map((s) => (kind === "part" ? s.initial_damage_area : s.initial_damage_type)), ...(kind === "part" ? ((D && D.spareparts) || []).map((p) => p.vehicle_part) : [])];
    return [...new Set(vals.filter((x) => !bad(x)).map(String))].sort();
  };
  const options = () => ({ part: vocab("part"), damage_type: vocab("damage_type"), severity: A.SEVERITIES, repair_action: A.REPAIR_ACTIONS });

  /* state tampilan bersama (viewer & kartu): foto aktif, temuan terpilih, mode gambar box */
  const ui = (a) => { const all = (state.pv = state.pv || {}); return all[a.assessment_id] || (all[a.assessment_id] = { photo: 0, tab: "photo", sel: null, draw: null, open: {} }); };
  const nextManualId = (a) => { const d = draft(a), ids = d.added.map((x) => x.id); let n = 1; while (ids.includes("MN" + String(n).padStart(2, "0"))) n++; return "MN" + String(n).padStart(2, "0"); };


  // ================= BACKEND AI ASSESSMENT MAPPER =================

  const backendAssessmentId = (serviceRequestId) => `API-${serviceRequestId}`;

  const numberOrNull = (value) => {
    const n = Number(value);
    return value == null || value === "" || !Number.isFinite(n) ? null : n;
  };

  function backendAngle(filename) {
    const name = String(filename || "").toLowerCase();

    if (name.includes("front")) return "front";
    if (name.includes("rear") || name.includes("back")) return "rear";
    if (name.includes("left")) return "left";
    if (name.includes("right")) return "right";

    return "detail";
  }

  function backendBox(raw, width, height) {
    if (!raw || !CVBoxAvailable()) return null;

    let box = null;

    if (Array.isArray(raw) && raw.length >= 4) {
      box = {
        format: "xyxy",
        x1: numberOrNull(raw[0]),
        y1: numberOrNull(raw[1]),
        x2: numberOrNull(raw[2]),
        y2: numberOrNull(raw[3])
      };
    } else if (
      typeof raw === "object" &&
      raw.x1 != null && raw.y1 != null &&
      raw.x2 != null && raw.y2 != null
    ) {
      box = {
        format: "xyxy",
        x1: numberOrNull(raw.x1),
        y1: numberOrNull(raw.y1),
        x2: numberOrNull(raw.x2),
        y2: numberOrNull(raw.y2)
      };
    }

    if (!box || Object.values(box).some((v) => v == null)) return null;

    return window.SAVERA_CV.toUiBox(box, width, height);
  }

  function CVBoxAvailable() {
    return !!(
      window.SAVERA_CV &&
      typeof window.SAVERA_CV.toUiBox === "function"
    );
  }

  function mapBackendDetection(detection, photoId, index, width, height) {
    const CV = window.SAVERA_CV || {};

    const rawPart = detection.part ?? null;
    const rawPartId = detection.part_id ?? null;
    const rawDamage = detection.label ?? null;

    const mappedPart = rawPart != null && CV.mapLabel
      ? CV.mapLabel("part", rawPart)
      : null;

    const mappedDamage = rawDamage != null && CV.mapLabel
      ? CV.mapLabel("damage_type", rawDamage)
      : null;

    const rawBox = detection.bbox ?? null;

    return {
      id: `DET-${photoId}-${index + 1}`,

      part: mappedPart && mappedPart.mapped
        ? mappedPart.value
        : null,

      // Simpan label mentah agar informasi komponen tidak hilang.
      cv_label: {
        part: rawPart || rawPartId || "unknown",
        damage_type: rawDamage || "unknown"
      },

      damage_type: mappedDamage && mappedDamage.mapped
        ? mappedDamage.value
        : rawDamage,

      severity: null,

      part_confidence: numberOrNull(detection.part_confidence),
      damage_type_confidence: numberOrNull(detection.confidence),
      severity_confidence: null,

      bbox: backendBox(rawBox, width, height),
      bbox_source: rawBox ? "ai" : null,

      source: "ai",

      raw_part: rawPart,
      part_id: rawPartId,
      raw_damage_label: rawDamage,
      damage_label_id: detection.label_id ?? null
    };
  }


  function mapBackendPhoto(photo, aiAssessment) {
    const width = numberOrNull(
      aiAssessment && aiAssessment.image_width
    ) || 0;

    const height = numberOrNull(
      aiAssessment && aiAssessment.image_height
    ) || 0;

    const rawDetections = aiAssessment &&
      Array.isArray(aiAssessment.detections)
      ? aiAssessment.detections
      : [];

    const severity = aiAssessment && aiAssessment.severity
      ? aiAssessment.severity
      : null;

    const mappedSeverity = severity && window.SAVERA_CV &&
      window.SAVERA_CV.mapLabel
      ? window.SAVERA_CV.mapLabel("severity", severity.level)
      : null;

    return {
      id: `PHOTO-${photo.photo_id}`,
      backend_photo_id: photo.photo_id,

      angle: backendAngle(photo.original_filename),
      url: photo.url,

      width: width || null,
      height: height || null,

      captured_at: photo.uploaded_at || null,
      original_filename: photo.original_filename || null,

      detections: rawDetections.map((d, i) =>
        mapBackendDetection(d, photo.photo_id, i, width, height)
      ),

      // Metadata AI tingkat foto.
      ai_severity: severity ? {
        label: severity.level ?? null,
        value: mappedSeverity && mappedSeverity.mapped
          ? mappedSeverity.value
          : severity.level ?? null,
        level_id: severity.level_id ?? null,
        confidence: numberOrNull(severity.confidence),
        probabilities: severity.probabilities || null
      } : null,

      ai_description: aiAssessment
        ? aiAssessment.description ?? null
        : null,

      ai_assessment_id: aiAssessment
        ? aiAssessment.assessment_id ?? null
        : null
    };
  }

  function buildBackendAssessment(sr, photosData, assessmentsData) {
    const serviceRequestId = sr.service_request_id;
    const assessmentId = backendAssessmentId(serviceRequestId);

    const existing = A.api.find(
      (item) => item.assessment_id === assessmentId
    );

    const assessments = assessmentsData.assessments || [];
    const photos = photosData.photos || [];

    // Pilih hasil AI terbaru untuk setiap foto.
    const latestByPhoto = new Map();

    assessments
      .slice()
      .sort((a, b) =>
        new Date(a.created_at || 0) - new Date(b.created_at || 0)
      )
      .forEach((item) => {
        latestByPhoto.set(String(item.photo_id), item);
      });

    const mappedPhotos = photos.map((photo) => {
      const ai = latestByPhoto.get(String(photo.photo_id)) || null;
      return mapBackendPhoto(photo, ai);
    });

    return {
      assessment_id: assessmentId,
      service_request_id: serviceRequestId,

      created_at: assessments.length
        ? assessments[assessments.length - 1].created_at
        : sr.request_date,

      vehicle: {
        brand: sr.brand,
        model: sr.model,
        year: sr.year,
        plate_number: sr.plate_number
      },

      complaint: sr.customer_complaint || "",

      photos: mappedPhotos,

      // Pertahankan hasil kerja mekanik ketika data dimuat ulang.
      review: existing && existing.review
        ? clone(existing.review)
        : A.emptyReview(),

      pricing: existing && existing.pricing
        ? clone(existing.pricing)
        : { discount: 0, tax_rate: 0.11 },

      costing: existing ? existing.costing : null,
      summary: existing ? existing.summary : null,

      decision: existing && existing.decision
        ? clone(existing.decision)
        : { status: "pending", by: null, at: null, notes: "" },

      documents: existing && existing.documents
        ? clone(existing.documents)
        : []
    };
  }

  function isBackendAssessment(sr) {
    return !!(
      sr &&
      typeof sr.assessment_id === "string" &&
      sr.assessment_id.startsWith("API-")
    );
  }

  async function loadBackendAssessment(sr) {
    if (!sr || !sr.service_request_id) {
      throw new Error("Service Request tidak valid.");
    }

    const API = window.SAVERA_API;

    if (
      !API ||
      typeof API.fetchServiceRequestPhotos !== "function" ||
      typeof API.fetchServiceRequestAIAssessments !== "function"
    ) {
      throw new Error("API foto atau AI Assessment belum tersedia.");
    }

    const [photosData, assessmentsData] = await Promise.all([
      API.fetchServiceRequestPhotos(sr.service_request_id),
      API.fetchServiceRequestAIAssessments(sr.service_request_id)
    ]);

    const assessment = buildBackendAssessment(
      sr,
      photosData,
      assessmentsData
    );

    const index = A.api.findIndex(
      (item) => item.assessment_id === assessment.assessment_id
    );

    if (index >= 0) {
      A.api[index] = assessment;
    } else {
      A.api.push(assessment);
    }

    // Hubungkan SR dengan assessment backend.
    sr.assessment_id = assessment.assessment_id;

    return assessment;
  }

  V.review = {
    assessmentOf,
    srOf,
    editable,
    draft,
    working,
    discard,
    commit,
    options,
    ui,
    engine,
    nextManualId,
    isBackendAssessment,
    loadBackendAssessment
  };
})();
