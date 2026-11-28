
/* SAVERA - API layer: mock data, backend analytics, and workshop authentication */
(function (root) {
  "use strict";

  const RESOURCES = ["revenue", "demand", "segments", "ops"];

  const REQUIRED = {
    revenue: ["unit", "weekly.actual", "weekly.forecast", "monthly.actual", "monthly.forecast"],
    demand: ["periods", "parts", "forecast_by_part"],
    segments: ["profiles", "customers"],
    ops: ["by_action", "by_severity", "by_damage"],
  };

  const getPath = (o, p) =>
    p.split(".").reduce((x, k) => (x == null ? undefined : x[k]), o);

  function validate(name, data) {
    if (!RESOURCES.includes(name)) return [`resource tidak dikenal: ${name}`];
    if (!data || typeof data !== "object") return ["data kosong"];
    return (REQUIRED[name] || [])
      .filter((p) => getPath(data, p) == null)
      .map((p) => `kolom "${p}" tidak ada`);
  }

  function merge(name, ds, md) {
    const a = (ds && ds[name]) || null;
    const b = (md && md[name]) || null;
    if (!a && !b) return null;

    const out = Object.assign({}, a || {});
    Object.keys(b || {}).forEach((k) => {
      const x = out[k], y = b[k];
      out[k] =
        x && y &&
        typeof x === "object" &&
        typeof y === "object" &&
        !Array.isArray(x) &&
        !Array.isArray(y)
          ? Object.assign({}, x, y)
          : y;
    });

    out.meta = Object.assign(
      {},
      (ds && ds.meta) || {},
      (md && md.meta) || {}
    );
    return out;
  }

  function create(env) {
    const cfg = Object.assign(
      {
        mode: "mock",
        baseUrl: "http://127.0.0.1:8000",
        timeoutMs: 15000,
      },
      (env && env.config) || {}
    );

    const cache = {};
    const listeners = new Set();

    function getToken() {
      try {
        return root.sessionStorage
          ? root.sessionStorage.getItem("savera_auth_token")
          : null;
      } catch (_) {
        return null;
      }
    }

    function getAuthUser() {
      try {
        const raw = root.sessionStorage
          ? root.sessionStorage.getItem("savera_auth_user")
          : null;
        return raw ? JSON.parse(raw) : null;
      } catch (_) {
        return null;
      }
    }

    function saveSession(token, user) {
      try {
        if (!root.sessionStorage) {
          throw new Error("Session Storage tidak tersedia di browser.");
        }
        root.sessionStorage.setItem("savera_auth_token", token);
        root.sessionStorage.setItem("savera_auth_user", JSON.stringify(user));
      } catch (e) {
        throw new Error("Sesi tidak dapat disimpan: " + e.message);
      }
    }

    function clearSession() {
      try {
        if (root.sessionStorage) {
          root.sessionStorage.removeItem("savera_auth_token");
          root.sessionStorage.removeItem("savera_auth_user");
        }
      } catch (_) {
        // Abaikan jika storage tidak tersedia.
      }
    }

    function apiUrl(path) {
      return `${String(cfg.baseUrl).replace(/\/$/, "")}${path}`;
    }

    async function readResponse(response) {
      let data = {};
      try {
        data = await response.json();
      } catch (_) {
        data = {};
      }

      if (!response.ok) {
        const message =
          data.detail ||
          data.non_field_errors?.[0] ||
          data.email?.[0] ||
          data.password?.[0] ||
          `HTTP ${response.status}`;
        throw new Error(message);
      }
      return data;
    }

    async function login(email, password, expectedRole = "workshop") {
      const url = apiUrl("/api/auth/token/");

      let response;
      try {
        response = await fetch(url, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
          },
          body: JSON.stringify({ email, password }),
        });
      } catch (e) {
        throw new Error(
          `Backend tidak dapat dihubungi. Pastikan Django berjalan. (${e.message})`
        );
      }

      const data = await readResponse(response);

      if (!data.token || !data.user) {
        throw new Error("Respons login backend tidak sesuai format.");
      }

      const user = data.user;

      if (
        expectedRole === "workshop" &&
        !user.is_staff &&
        !user.is_superuser
      ) {
        throw new Error("Akun ini tidak memiliki akses Workshop.");
      }

      if (
        expectedRole === "customer" &&
        (user.is_staff || user.is_superuser)
      ) {
        throw new Error("Gunakan pilihan login Workshop untuk akun ini.");
      }

      saveSession(data.token, user);
      configure({ mode: "http" });

      return { token: data.token, user };
    }

    async function fetchMe() {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi login tidak ditemukan. Silakan login kembali.");
      }

      let response;
      try {
        response = await fetch(apiUrl("/api/me/"), {
          method: "GET",
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
        });
      } catch (e) {
        throw new Error(`Gagal mengambil profil Customer. (${e.message})`);
      }

      return await readResponse(response);
    }

    async function fetchServiceRequests() {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi login tidak ditemukan. Silakan login kembali.");
      }

      let response;

      try {
        response = await fetch(apiUrl("/api/service-requests/"), {
          method: "GET",
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
        });
      } catch (e) {
        throw new Error(
          `Gagal mengambil Service Request. (${e.message})`
        );
      }

      const data = await readResponse(response);

      if (!Array.isArray(data)) {
        throw new Error(
          "Format daftar Service Request dari backend tidak sesuai."
        );
      }

      return data;
    }

    async function fetchRepairCostReferences() {
      const token = getToken();

      if (!token) {
        throw new Error(
          "Sesi login tidak ditemukan. Silakan login kembali."
        );
      }

      const url = apiUrl("/api/repair-costs/references/");

      let response;

      try {
        response = await fetch(url, {
          method: "GET",
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
        });
      } catch (e) {
        throw new Error(
          `Gagal mengambil referensi kerusakan. (${e.message})`
        );
      }

      const result = await readResponse(response);

      return result.data;
    }

    async function fetchServiceRequestAIAssessments(serviceRequestId) {
      const token = getToken();

      if (!token) {
        throw new Error(
          "Sesi login tidak ditemukan. Silakan login kembali."
        );
      }

      if (!serviceRequestId) {
        throw new Error("Service Request ID wajib diisi.");
      }

      let response;

      try {
        response = await fetch(
          apiUrl(
            `/api/service-requests/${encodeURIComponent(serviceRequestId)}/ai-assessments/`
          ),
          {
            method: "GET",
            headers: {
              Accept: "application/json",
              Authorization: `Token ${token}`,
            },
          }
        );
      } catch (e) {
        throw new Error(
          `Gagal mengambil AI Assessment. (${e.message})`
        );
      }

      const data = await readResponse(response);

      if (
        !data ||
        data.success !== true ||
        !Array.isArray(data.assessments)
      ) {
        throw new Error(
          "Format data AI Assessment dari backend tidak sesuai."
        );
      }

      return data;
    }


    async function fetchServiceRequestCostEstimate(
      serviceRequestId,
      severity = null
    ) {
      const token = getToken();

      if (!token) {
        throw new Error(
          "Sesi login tidak ditemukan. Silakan login kembali."
        );
      }

      if (!serviceRequestId) {
        throw new Error("Service Request ID wajib diisi.");
      }

      const query = severity
        ? `?severity=${encodeURIComponent(severity)}`
        : "";

      let response;

      try {
        response = await fetch(
          apiUrl(
            `/api/service-requests/${encodeURIComponent(serviceRequestId)}/cost-estimate/${query}`
          ),
          {
            method: "GET",
            headers: {
              Accept: "application/json",
              Authorization: `Token ${token}`,
            },
          }
        );
      } catch (e) {
        throw new Error(
          `Gagal mengambil estimasi biaya. (${e.message})`
        );
      }

      const data = await readResponse(response);

      if (!data || data.success !== true) {
        throw new Error(
          data?.message ||
          "Format estimasi biaya dari backend tidak sesuai."
        );
      }

      return data;
    }



    async function fetchServiceRequestPhotos(serviceRequestId) {
      const token = getToken();

      if (!token) {
        throw new Error(
          "Sesi login tidak ditemukan. Silakan login kembali."
        );
      }

      if (!serviceRequestId) {
        throw new Error("Service Request ID wajib diisi.");
      }

      let response;

      try {
        response = await fetch(
          apiUrl(
            `/api/service-requests/${encodeURIComponent(serviceRequestId)}/photos/`
          ),
          {
            method: "GET",
            headers: {
              Accept: "application/json",
              Authorization: `Token ${token}`,
            },
          }
        );
      } catch (e) {
        throw new Error(
          `Gagal mengambil foto Service Request. (${e.message})`
        );
      }

      const data = await readResponse(response);

      if (!data || !Array.isArray(data.photos)) {
        throw new Error(
          "Format data foto Service Request dari backend tidak sesuai."
        );
      }

      return data;
    }


    async function createServiceRequest(payload) {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi login tidak ditemukan. Silakan login kembali.");
      }

      let response;

      try {
        response = await fetch(apiUrl("/api/service-requests/"), {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
            Authorization: `Token ${token}`,
          },
          body: JSON.stringify(payload),
        });
      } catch (e) {
        throw new Error(
          `Gagal mengirim Service Request. (${e.message})`
        );
      }

      return await readResponse(response);
    }

    async function uploadServiceRequestPhoto(serviceRequestId, photoFile) {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi login tidak ditemukan. Silakan login kembali.");
      }

      if (!serviceRequestId || !photoFile) {
        throw new Error("Service Request ID dan file foto wajib diisi.");
      }

      const formData = new FormData();
      formData.append("photo", photoFile, photoFile.name);

      let response;

      try {
        response = await fetch(
          apiUrl(
            `/api/service-requests/${encodeURIComponent(serviceRequestId)}/photos/`
          ),
          {
            method: "POST",
            headers: {
              Accept: "application/json",
              Authorization: `Token ${token}`,
            },
            body: formData,
          }
        );
      } catch (e) {
        throw new Error(`Gagal mengunggah foto. (${e.message})`);
      }

      return await readResponse(response);
    }


    async function predictServiceRequestPhoto(serviceRequestId, photoId) {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi login tidak ditemukan. Silakan login kembali.");
      }

      if (!serviceRequestId || !photoId) {
        throw new Error("Service Request ID dan Photo ID wajib diisi.");
      }

      let response;

      try {
        response = await fetch(
          apiUrl(
            `/api/service-requests/${encodeURIComponent(serviceRequestId)}/photos/${encodeURIComponent(photoId)}/predict/`
          ),
          {
            method: "POST",
            headers: {
              Accept: "application/json",
              Authorization: `Token ${token}`,
            },
          }
        );
      } catch (e) {
        throw new Error(`Gagal menjalankan prediksi foto. (${e.message})`);
      }

      return await readResponse(response);
    }


    function logout() {
      clearSession();
      configure({ mode: "mock" });
    }

    function configure(options) {
      Object.assign(cfg, options || {});
      Object.keys(cache).forEach((k) => delete cache[k]);
      listeners.forEach((fn) => {
        try {
          fn("config", "changed");
        } catch (_) {}
      });
      return cfg;
    }

    async function fetchHttp(name) {
      const url = apiUrl(
        `/api/v1/analytics/${encodeURIComponent(name)}/`
      );

      const headers = { Accept: "application/json" };
      const token = getToken();
      if (token) headers.Authorization = `Token ${token}`;

      const ctl =
        typeof AbortController !== "undefined"
          ? new AbortController()
          : null;

      const timer = ctl
        ? setTimeout(() => ctl.abort(), cfg.timeoutMs)
        : null;

      try {
        const response = await fetch(url, {
          headers,
          signal: ctl ? ctl.signal : undefined,
        });
        return await readResponse(response);
      } catch (e) {
        if (e.name === "AbortError") {
          throw new Error("Permintaan ke backend melewati batas waktu.");
        }
        if (e.message && e.message.startsWith("HTTP ")) throw e;
        throw new Error(
          `${url} tidak bisa dihubungi (${e.message || e})`
        );
      } finally {
        if (timer) clearTimeout(timer);
      }
    }

    async function fetchModelPerformance() {
      const token = getToken();
      if (!token) {
        throw new Error("Sesi Workshop tidak ditemukan. Silakan login kembali.");
      }

      const url = apiUrl("/api/v1/analytics/model-performance/");
      let response;

      try {
        response = await fetch(url, {
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
        });
      } catch (e) {
        throw new Error(
          `Model Performance tidak dapat diakses (${e.message})`
        );
      }

      return await readResponse(response);
    }

    async function fetchPPICRecommendations() {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi Workshop tidak ditemukan. Silakan login kembali.");
      }

      const url = apiUrl("/api/ppic/recommendations/");
      const ctl =
        typeof AbortController !== "undefined"
          ? new AbortController()
          : null;

      const timer = ctl
        ? setTimeout(() => ctl.abort(), cfg.timeoutMs)
        : null;

      try {
        const response = await fetch(url, {
          method: "GET",
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
          signal: ctl ? ctl.signal : undefined,
        });

        const data = await readResponse(response);

        if (!data.success || !Array.isArray(data.data)) {
          throw new Error("Format respons PPIC dari backend tidak sesuai.");
        }

        return data;
      } catch (e) {
        if (e.name === "AbortError") {
          throw new Error("Permintaan data PPIC melewati batas waktu.");
        }

        if (e.message && e.message.startsWith("HTTP ")) {
          throw e;
        }

        if (
          e.message === "Format respons PPIC dari backend tidak sesuai."
        ) {
          throw e;
        }

        throw new Error(
          `Data PPIC tidak dapat diakses (${e.message || e})`
        );
      } finally {
        if (timer) clearTimeout(timer);
      }
    }

async function fetchInventory() {
  const token = getToken();

  if (!token) {
    throw new Error("Sesi Workshop tidak ditemukan. Silakan login kembali.");
  }

  const url = apiUrl("/api/inventory/");
  const ctl =
    typeof AbortController !== "undefined"
      ? new AbortController()
      : null;

  const timer = ctl
    ? setTimeout(() => ctl.abort(), cfg.timeoutMs)
    : null;

  try {
    const response = await fetch(url, {
      method: "GET",
      headers: {
        Accept: "application/json",
        Authorization: `Token ${token}`,
      },
      signal: ctl ? ctl.signal : undefined,
    });

    const data = await readResponse(response);

    if (!data.success || !Array.isArray(data.data)) {
      throw new Error("Format respons Inventory dari backend tidak sesuai.");
    }

    return data;
  } catch (e) {
    if (e.name === "AbortError") {
      throw new Error("Permintaan data Inventory melewati batas waktu.");
    }

    throw e;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

    async function fetchInventoryTransactions() {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi Workshop tidak ditemukan. Silakan login kembali.");
      }

      const url = apiUrl("/api/inventory/transactions/");
      const ctl =
        typeof AbortController !== "undefined"
          ? new AbortController()
          : null;

      const timer = ctl
        ? setTimeout(() => ctl.abort(), cfg.timeoutMs)
        : null;

      try {
        const response = await fetch(url, {
          method: "GET",
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
          signal: ctl ? ctl.signal : undefined,
        });

        const data = await readResponse(response);

        if (!data.success || !Array.isArray(data.data)) {
          throw new Error("Format respons Transaction History tidak sesuai.");
        }

        return data;
      } catch (e) {
        if (e.name === "AbortError") {
          throw new Error("Permintaan riwayat transaksi melewati batas waktu.");
        }

        throw e;
      } finally {
        if (timer) clearTimeout(timer);
      }
    }

    async function createInventoryTransaction(payload) {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi Workshop tidak ditemukan. Silakan login kembali.");
      }

      const url = apiUrl("/api/inventory/transactions/");
      const ctl =
        typeof AbortController !== "undefined"
          ? new AbortController()
          : null;

      const timer = ctl
        ? setTimeout(() => ctl.abort(), cfg.timeoutMs)
        : null;

      try {
        const response = await fetch(url, {
          method: "POST",
          headers: {
            Accept: "application/json",
            "Content-Type": "application/json",
            Authorization: `Token ${token}`,
          },
          body: JSON.stringify(payload),
          signal: ctl ? ctl.signal : undefined,
        });

        const data = await readResponse(response);

        if (!data.success) {
          throw new Error(
            data.message || "Transaksi Inventory gagal disimpan."
          );
        }

        return data;
      } catch (e) {
        if (e.name === "AbortError") {
          throw new Error("Permintaan transaksi melewati batas waktu.");
        }

        throw e;
      } finally {
        if (timer) clearTimeout(timer);
      }
    }


    async function requestRepairQueue(path, method = "GET") {
      const token = getToken();

      if (!token) {
        throw new Error("Sesi Workshop tidak ditemukan. Silakan login kembali.");
      }

      const url = apiUrl(path);
      const ctl =
        typeof AbortController !== "undefined"
          ? new AbortController()
          : null;

      const timer = ctl
        ? setTimeout(() => ctl.abort(), cfg.timeoutMs)
        : null;

      try {
        const response = await fetch(url, {
          method,
          headers: {
            Accept: "application/json",
            Authorization: `Token ${token}`,
          },
          signal: ctl ? ctl.signal : undefined,
        });

        const data = await readResponse(response);

        if (!data.success) {
          throw new Error(
            data.message || "Permintaan Repair Queue gagal."
          );
        }

        return data;
      } catch (e) {
        if (e.name === "AbortError") {
          throw new Error("Permintaan Repair Queue melewati batas waktu.");
        }

        throw e;
      } finally {
        if (timer) clearTimeout(timer);
      }
    }

    async function fetchRepairQueue() {
      const data = await requestRepairQueue("/api/repair-queue/");

      if (!Array.isArray(data.data)) {
        throw new Error("Format respons Repair Queue dari backend tidak sesuai.");
      }

      return data;
    }

    async function startRepairQueue(queueId) {
      if (!queueId) throw new Error("Queue ID tidak ditemukan.");

      return requestRepairQueue(
        `/api/repair-queue/${encodeURIComponent(queueId)}/start/`,
        "POST"
      );
    }

    async function completeRepairQueue(queueId) {
      if (!queueId) throw new Error("Queue ID tidak ditemukan.");

      return requestRepairQueue(
        `/api/repair-queue/${encodeURIComponent(queueId)}/complete/`,
        "POST"
      );
    }


    function fetchMock(name) {
      return new Promise((resolve, reject) => {
        const ds = env.dataset();
        const md = env.models();

        if (!ds && !md) {
          return reject(
            new Error(
              "Dataset demo belum dimuat. Periksa savera-dataset.js dan savera-model-results.js."
            )
          );
        }

        const data = merge(name, ds, md);
        if (!data) {
          return reject(new Error(`Resource "${name}" tidak ditemukan.`));
        }

        setTimeout(() => resolve(data), 0);
      });
    }

    function load(name, opts) {
      const c = cache[name];

      if (
        c &&
        !(opts && opts.reload) &&
        (c.status === "ready" || c.status === "loading")
      ) {
        return c.promise;
      }

      const entry = (cache[name] = {
        status: "loading",
        data: c ? c.data : null,
        error: null,
        promise: null,
      });

      entry.promise = (
        cfg.mode === "http" ? fetchHttp(name) : fetchMock(name)
      )
        .then((data) => {
          const problems = validate(name, data);
          if (problems.length) {
            throw new Error(
              "Format data tidak sesuai kontrak: " + problems.join(", ")
            );
          }
          Object.assign(entry, {
            status: "ready",
            data,
            error: null,
          });
          return data;
        })
        .catch((err) => {
          Object.assign(entry, {
            status: "error",
            error: (err && err.message) || String(err),
          });
          throw err;
        })
        .finally(() => {
          listeners.forEach((fn) => {
            try {
              fn(name, entry.status);
            } catch (_) {}
          });
        });

      entry.promise.catch(() => {});
      return entry.promise;
    }

    const peek = (name) => {
      const c = cache[name];
      return c
        ? { status: c.status, data: c.data, error: c.error }
        : { status: "idle", data: null, error: null };
    };

    const use = (name) => {
      const p = peek(name);
      if (p.status === "idle") load(name);
      return peek(name);
    };

    const onChange = (fn) => {
      listeners.add(fn);
      return () => listeners.delete(fn);
    };

    return {
      config: cfg,
      resources: RESOURCES,
      login,
      fetchMe,
      fetchServiceRequests,
      fetchRepairCostReferences,
      fetchServiceRequestAIAssessments,
      fetchServiceRequestCostEstimate,
      fetchServiceRequestPhotos,
      createServiceRequest,
      uploadServiceRequestPhoto,
      predictServiceRequestPhoto,
      logout,
      getToken,
      getAuthUser,
      configure,
      fetchModelPerformance,
      fetchPPICRecommendations,
      fetchInventory,
      fetchInventoryTransactions,
      createInventoryTransaction,
      fetchRepairQueue,
      startRepairQueue,
      completeRepairQueue,
      load,
      peek,
      use,
      onChange,
      validate,
      merge,
      clear: () => Object.keys(cache).forEach((k) => delete cache[k]),
    };
  }

  const api = { create, validate, merge, RESOURCES };

  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
    return;
  }

  root.SAVERA_API = create({
    config: root.SAVERA_API_CONFIG,
    dataset: () => root.SAVERA_DATASET || null,
    models: () => root.SAVERA_MODEL_RESULTS || null,
  });

  root.SAVERA_API.create = create;
  let ppicLoaded = false;
  let ppicLoading = false;

  root.after_w_ppic = async function () {
    if (ppicLoaded || ppicLoading) return;

    const api = root.SAVERA_API;
    const v2 = root.SAVERA_V2;

    if (!api || !v2 || typeof api.fetchPPICRecommendations !== "function") {
      return;
    }

    ppicLoading = true;

    try {
      const result = await api.fetchPPICRecommendations();

      root.SAVERA_PPIC_DATA = result.data.map((item) => ({
        id: item.part_id,
        part: item.part_name,
        veh: `${item.brand} ${item.model}`,
        stock: item.current_stock,
        fc: item.forecast_demand,
        pend: item.pending_po_quantity,
        rec: item.recommended_order_quantity,
        prio: item.priority,
        status: item.recommendation_status,
      }));

      ppicLoaded = true;
      v2.renderContent();
    } catch (error) {
      console.error("PPIC API error:", error);
      root.SAVERA_PPIC_ERROR = error.message || "Gagal mengambil data PPIC.";
    } finally {
      ppicLoading = false;
    }
  };  

  root.refreshPPICRecommendations = async function () {
    if (ppicLoading) return root.SAVERA_PPIC_DATA || [];

    ppicLoaded = false;
    root.SAVERA_PPIC_ERROR = null;

    await root.after_w_ppic();

    return root.SAVERA_PPIC_DATA || [];
  };

})(typeof window !== "undefined" ? window : globalThis);
