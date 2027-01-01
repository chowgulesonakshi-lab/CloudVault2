import { useEffect, useState } from "react";
import axios from "axios";
import "./SavingsSimulator.css";

const API_BASE = import.meta.env.DEV ? "" : (import.meta.env.VITE_API_URL || "https://cloudvault2-api.onrender.com").replace(/\/+$/, "").replace(/\/api$/i, "");
const API_URL = API_BASE ? `${API_BASE}/api` : "/api";
const GIB = 1024 ** 3;
const STORAGE_CLASSES = [
  { value: "STANDARD", label: "S3 Standard" },
  { value: "STANDARD_IA", label: "S3 Standard-IA" },
  { value: "ONEZONE_IA", label: "S3 One Zone-IA" },
  { value: "INTELLIGENT_TIERING", label: "S3 Intelligent-Tiering" },
  { value: "GLACIER_IR", label: "S3 Glacier Instant Retrieval" },
  { value: "GLACIER", label: "S3 Glacier Flexible Retrieval" },
  { value: "DEEP_ARCHIVE", label: "S3 Glacier Deep Archive" },
];

const initialObjects = [];

function simulateLocally(objects, transitions, rates) {
  const current = { storage_classes: {} };
  const projected = { storage_classes: {} };
  const missingCurrent = new Set();
  const missingProjected = new Set();
  let currentCost = 0;
  let projectedCost = 0;
  let totalBytes = 0;
  const changes = [];
  for (const item of objects) {
    const size = Math.round(Number(item.sizeGiB) * GIB);
    const from = item.currentClass;
    const to = transitions[item.key] || from;
    totalBytes += size;
    for (const [summary, storageClass] of [[current, from], [projected, to]]) {
      const entry = summary.storage_classes[storageClass] || (summary.storage_classes[storageClass] = { object_count: 0, size_bytes: 0, estimated_monthly_storage_cost_usd: null });
      entry.object_count += 1;
      entry.size_bytes += size;
    }
    if (rates[from] === undefined) missingCurrent.add(from); else currentCost += size / GIB * rates[from];
    if (rates[to] === undefined) missingProjected.add(to); else projectedCost += size / GIB * rates[to];
    if (from !== to) changes.push({ key: item.key, size_bytes: size, from_storage_class: from, to_storage_class: to });
  }
  for (const summary of [current, projected]) {
    for (const [storageClass, entry] of Object.entries(summary.storage_classes)) {
      if (rates[storageClass] !== undefined) entry.estimated_monthly_storage_cost_usd = Number((entry.size_bytes / GIB * rates[storageClass]).toFixed(6));
    }
  }
  const complete = missingCurrent.size === 0 && missingProjected.size === 0;
  const before = missingCurrent.size ? null : Number(currentCost.toFixed(6));
  const after = missingProjected.size ? null : Number(projectedCost.toFixed(6));
  const net = complete ? Number((currentCost - projectedCost).toFixed(6)) : null;
  return {
    object_count: objects.length, total_size_bytes: totalBytes,
    current: { ...current, estimated_monthly_storage_cost_usd: before },
    projected: { ...projected, estimated_monthly_storage_cost_usd: after },
    comparison: { estimated_monthly_net_savings_usd: net, estimated_annual_net_savings_usd: net === null ? null : Number((net * 12).toFixed(6)), estimated_savings_percent: net === null || before === 0 ? null : Number((net / before * 100).toFixed(4)), status: complete ? "complete" : "missing_storage_class_rates", changed_object_count: changes.length },
    changes, assumptions: ["Demo calculation uses only the displayed sample inventory.", "AWS-published regional storage rates are used when available; manually edited rates override fetched values.", "Only storage-capacity charges are estimated; retrieval, requests, transfer, minimum-duration charges, minimum billable sizes, replication and taxes are excluded."]
  };
}
function formatUsd(value) {
  if (value === null || value === undefined) return "Unavailable";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: 4,
    maximumFractionDigits: 6,
  }).format(value);
}

export default function SavingsSimulator({ demoMode = false, selectedBucket: activeBucket = "", demoObjects = [] }) {
  const [objects, setObjects] = useState(initialObjects);
  const [ratesByClass, setRatesByClass] = useState({});
  const [pricingInfo, setPricingInfo] = useState(null);
  const [pricingLoading, setPricingLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [buckets, setBuckets] = useState([]);
  const [selectedBucket, setSelectedBucket] = useState("");
  const [bucketLoading, setBucketLoading] = useState(false);
  const [inventoryContext, setInventoryContext] = useState(null);
  const [prefix, setPrefix] = useState("");
  const [maxObjects, setMaxObjects] = useState("5000");
  useEffect(() => {
    if (!demoMode || !activeBucket || !demoObjects.length) return;
    const loaded = demoObjects.map((item) => {
      const age = item.last_modified ? Math.floor((Date.now() - new Date(item.last_modified).getTime()) / 86400000) : 0;
      const review = (item.storage_class || "STANDARD") === "STANDARD" && item.size_bytes >= 131072 && age >= 90;
      return { id: item.key, key: item.key, sizeGiB: String(item.size_bytes / GIB), currentClass: item.storage_class || "STANDARD", targetClass: review ? "STANDARD_IA" : (item.storage_class || "STANDARD") };
    });
    setObjects(loaded);
    setInventoryContext({ bucket: activeBucket, region: "ap-south-1", inventory: { object_count: loaded.length, pages_scanned: 1, total_size_bytes: loaded.reduce((n, item) => n + Number(item.sizeGiB) * GIB, 0), scan_complete: true }, review: { warning: "Demo sample only. Last-modified dates do not prove infrequent access." }, analysis: { recommendations: [] } });
    setPricingLoading(true);
    axios.get(API_URL + "/pricing/s3", { params: { region: "ap-south-1", classes: [...new Set(loaded.flatMap((item) => [item.currentClass, item.targetClass]))].join(",") }, timeout: 20000 })
      .then((response) => { setRatesByClass((current) => ({ ...current, ...Object.fromEntries(Object.entries(response.data.rates || {}).map(([key, value]) => [key, String(value)])) })); setPricingInfo(response.data); })
      .catch((err) => setPricingInfo({ error: err.response?.data?.error || `Pricing request failed (${err.code || "network error"}): ${err.message}. API: ${API_URL}/pricing/s3. Check VITE_API_URL and backend availability; manual rates can still be entered.` }))
      .finally(() => setPricingLoading(false));
  }, [demoMode, activeBucket, demoObjects]);

  const refreshPricing = async () => {
    const region = inventoryContext?.region || (demoMode ? "ap-south-1" : "");
    const classes = [...new Set(objects.flatMap((item) => [item.currentClass, item.targetClass]).filter(Boolean))];
    if (!region || classes.length === 0) {
      setPricingInfo({ error: "Load an inventory or add scenario objects before refreshing regional AWS pricing." });
      return;
    }
    setPricingLoading(true);
    try {
      const response = await axios.get(`${API_URL}/pricing/s3`, {
        params: { region, classes: classes.join(","), refresh: "true" },
        timeout: 30000,
      });
      const fetchedRates = Object.fromEntries(
        Object.entries(response.data.rates || {}).map(([key, value]) => [key, String(value)])
      );
      setRatesByClass((current) => ({ ...current, ...fetchedRates }));
      setPricingInfo(response.data);
      setResult(null);
    } catch (err) {
      setPricingInfo((current) => ({
        ...(current || {}),
        error: err.response?.data?.error || `Could not refresh AWS pricing (${err.code || "network error"}): ${err.message}`,
      }));
    } finally {
      setPricingLoading(false);
    }
  };

  const updateObject = (id, field, value) => {
    setObjects((current) =>
      current.map((item) => item.id === id ? { ...item, [field]: value } : item)
    );
    setResult(null);
    setInventoryContext(null);
  };

  const addObject = () => {
    setObjects((current) => [
      ...current,
      {
        id: Date.now() + Math.random(),
        key: "",
        sizeGiB: "1",
        currentClass: "STANDARD",
        targetClass: "STANDARD_IA",
      },
    ]);
    setResult(null);
    setInventoryContext(null);
  };

  const removeObject = (id) => {
    setObjects((current) => current.filter((item) => item.id !== id));
    setResult(null);
    setInventoryContext(null);
  };

  const discoverBuckets = async () => {
    setError("");
    setBucketLoading(true);
    try {
      const response = await axios.get(`${API_URL}/aws/s3/buckets`);
      const availableBuckets = response.data.buckets || [];
      setBuckets(availableBuckets);
      setSelectedBucket((current) =>
        availableBuckets.some((bucket) => bucket.name === current)
          ? current
          : availableBuckets[0]?.name || ""
      );
      if (availableBuckets.length === 0) {
        setError("No S3 buckets are available to the configured AWS identity.");
      }
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Unable to load S3 buckets. Check AWS credentials and permissions.");
    } finally {
      setBucketLoading(false);
    }
  };

  const loadInventoryScenario = async () => {
    if (!(demoMode ? activeBucket : selectedBucket)) {
      setError("Select an S3 bucket first.");
      return;
    }
    const limit = Number(maxObjects);
    if (!Number.isInteger(limit) || limit < 1 || limit > 10000) {
      setError("The inventory scan limit must be between 1 and 10,000 objects.");
      return;
    }

    setError("");
    setResult(null);
    setInventoryContext(null);
    setBucketLoading(true);
    try {
      if (demoMode) {
        const recommendations = [];
        const sampleObjects = demoObjects.map((item) => {
          const ageDays = item.last_modified ? Math.floor((Date.now() - new Date(item.last_modified).getTime()) / 86400000) : 0;
          const eligible = (item.storage_class || "STANDARD") === "STANDARD" && item.size_bytes >= 128 * 1024 && ageDays >= 90;
          if (eligible) recommendations.push({ key: item.key, current_storage_class: item.storage_class || "STANDARD", suggested_review: "STANDARD_IA", age_days: ageDays });
          return { id: item.key, key: item.key, sizeGiB: (item.size_bytes / GIB).toString(), currentClass: item.storage_class || "STANDARD", targetClass: eligible ? "STANDARD_IA" : (item.storage_class || "STANDARD") };
        });
        setObjects(sampleObjects);
        setInventoryContext({ bucket: activeBucket, region: "ap-south-1", inventory: { object_count: demoObjects.length, pages_scanned: 1, total_size_bytes: demoObjects.reduce((sum, item) => sum + (item.size_bytes || 0), 0), scan_complete: true }, review: { warning: "Demo sample only. Last-modified dates identify review candidates; they do not prove infrequent access." }, analysis: { recommendations } });
        setPricingLoading(true);
        try {
          const classes = [...new Set(sampleObjects.flatMap((item) => [item.currentClass, item.targetClass]))];
          const pricing = await axios.get(`${API_URL}/pricing/s3`, { params: { region: "ap-south-1", classes: classes.join(",") } });
          setRatesByClass(Object.fromEntries(Object.entries(pricing.data.rates || {}).map(([key, value]) => [key, String(value)])));
          setPricingInfo(pricing.data);
        } catch (pricingError) {
          setPricingInfo({ error: pricingError.response?.data?.error || `Pricing request failed (${pricingError.code || "network error"}): ${pricingError.message}. API: ${API_URL}/pricing/s3. Check VITE_API_URL and backend availability; manual rates can still be entered.` });
        } finally {
          setPricingLoading(false);
        }
        return;
      }
      const response = await axios.get(
        `${API_URL}/aws/s3/buckets/${encodeURIComponent(selectedBucket)}/savings-simulation`,
        { params: { max_objects: limit, candidate_age_days: 90, ...(prefix.trim() ? { prefix: prefix.trim() } : {}) } }
      );
      setInventoryContext(response.data);
      setResult(response.data.simulation);
      setPricingLoading(true);
      try {
        const classes = [...new Set((response.data.simulation?.current?.storage_classes ? Object.keys(response.data.simulation.current.storage_classes) : []))];
        const region = response.data.region || response.data.simulation?.region;
        if (region && classes.length) {
          const pricing = await axios.get(`${API_URL}/pricing/s3`, { params: { region, classes: classes.join(",") } });
          setRatesByClass(Object.fromEntries(Object.entries(pricing.data.rates || {}).map(([key, value]) => [key, String(value)])));
          setPricingInfo(pricing.data);
        } else {
          setPricingInfo({ error: "The bucket region was not returned by the inventory scan, so regional prices could not be selected safely." });
        }
      } catch (pricingError) {
        setPricingInfo({ error: pricingError.response?.data?.error || "Live AWS pricing could not be loaded." });
      } finally {
        setPricingLoading(false);
      }
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Unable to analyze this S3 inventory.");
    } finally {
      setBucketLoading(false);
    }
  };

  const runSimulation = async (event) => {
    event.preventDefault();
    setError("");
    setResult(null);
    setInventoryContext(null);

    const keys = objects.map((item) => item.key.trim());
    if (objects.length === 0) {
      setError("Add at least one inventory object.");
      return;
    }
    if (keys.some((key) => !key)) {
      setError("Every object needs a key or identifier.");
      return;
    }
    if (new Set(keys).size !== keys.length) {
      setError("Object keys must be unique.");
      return;
    }
    if (objects.some((item) => item.sizeGiB === "" || !Number.isFinite(Number(item.sizeGiB)) || Number(item.sizeGiB) < 0)) {
      setError("Object sizes must be valid non-negative GiB values.");
      return;
    }
    if (Object.values(ratesByClass).some((value) => value !== "" && (!Number.isFinite(Number(value)) || Number(value) < 0))) {
      setError("Storage rates must be non-negative numbers.");
      return;
    }

    const rates = Object.fromEntries(
      Object.entries(ratesByClass)
        .filter(([, value]) => value !== "")
        .map(([storageClass, value]) => [storageClass, Number(value)])
    );

    const inventory = objects.map((item) => ({
      key: item.key.trim(),
      size_bytes: Math.round(Number(item.sizeGiB) * GIB),
      storage_class: item.currentClass,
    }));
    const transitions = Object.fromEntries(
      objects
        .filter((item) => item.currentClass !== item.targetClass)
        .map((item) => [item.key.trim(), item.targetClass])
    );

    try {
      setLoading(true);
      if (demoMode) {
        setResult(simulateLocally(objects, transitions, rates));
      } else {
        const response = await axios.post(`${API_URL}/savings/simulate`, {
          objects: inventory,
          transitions,
          ...(Object.keys(rates).length > 0 ? { rates } : {}),
        });
        setResult(response.data.simulation);
      }
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Simulation failed. Check that the API is online.");
    } finally {
      setLoading(false);
    }
  };

  const comparison = result?.comparison;

  return (
    <section className="simulator-section">
      <div className="simulator-heading">
        <div>
          <p className="section-label">COST PLANNING</p>
          <h2>S3 savings simulator</h2>
          <p>Compare the storage cost of your current inventory with a proposed arrangement. No changes are made to AWS.</p>
        </div>
        <span className="simulation-tag">SIMULATION ONLY</span>
      </div>

      <div className="inventory-import">
        <div>
          <p className="section-label">{demoMode ? "USE THE DEMO INVENTORY" : "USE YOUR AWS INVENTORY"}</p>
          <h3>{demoMode ? "Start with the selected demo bucket" : "Start with an S3 bucket"}</h3>
          <p>{demoMode ? "Load the same sample objects used in Bucket Analysis and Optimization." : "Load object metadata, apply the existing review rules, and estimate the impact. This scan is read-only."}</p>
        </div>
        <div className="inventory-import-controls">
          {demoMode ? (
            <button type="button" className="primary-button" onClick={loadInventoryScenario} disabled={bucketLoading}>
              {bucketLoading ? "Loading..." : "Load demo inventory →"}
            </button>
          ) : (
            <>
              <button type="button" className="sim-secondary-button" onClick={discoverBuckets} disabled={bucketLoading}>
                {bucketLoading && buckets.length === 0 ? "Loading buckets..." : "Load S3 buckets"}
              </button>
              {buckets.length > 0 && (
                <>
                  <label>
                    <span>S3 bucket</span>
                    <select value={selectedBucket} onChange={(event) => { setSelectedBucket(event.target.value); setResult(null); setInventoryContext(null); }}>
                      {buckets.map((bucket) => <option key={bucket.name} value={bucket.name}>{bucket.name}</option>)}
                    </select>
                  </label>
                  <label>
                    <span>Prefix (optional)</span>
                    <input value={prefix} onChange={(event) => setPrefix(event.target.value)} placeholder="logs/ or archive/" />
                  </label>
                  <label>
                    <span>Maximum objects (1–10,000)</span>
                    <input type="number" min="1" max="10000" value={maxObjects} onChange={(event) => setMaxObjects(event.target.value)} />
                  </label>
                  <button type="button" className="primary-button" onClick={loadInventoryScenario} disabled={bucketLoading}>
                    {bucketLoading ? "Scanning..." : "Scan and simulate →"}
                  </button>
                </>
              )}
            </>
          )}
        </div>
        {inventoryContext && (
          <p className="inventory-import-note">
            Loaded {inventoryContext.inventory.object_count.toLocaleString()} objects from
            <strong> {inventoryContext.bucket}</strong>.
            {inventoryContext.inventory.scan_complete ? " Inventory scan complete." : " Partial scan: the configured object limit was reached."}
            {" "}The results below are based on this scanned snapshot.
          </p>
        )}
      </div>

      <form onSubmit={runSimulation}>
        <div className="simulator-subheading">
          <div>
            <h3>{inventoryContext ? "Loaded scenario inventory" : "Custom scenario"}</h3>
            <p>{inventoryContext ? "These objects are loaded from the selected inventory. Adjust proposed classes or add an object to compare a what-if arrangement." : "Add object details to model a hypothetical storage-class transition."}</p>
          </div>
          <button type="button" className="sim-secondary-button" onClick={addObject}>+ Add object</button>
        </div>

        <div className="scenario-table-wrap">
          <table className="scenario-table">
            <thead>
              <tr>
                <th>Object key</th>
                <th>Size (GiB)</th>
                <th>Current class</th>
                <th>Proposed class</th>
                <th aria-label="Actions"></th>
              </tr>
            </thead>
            <tbody>
              {objects.length === 0 ? (
                <tr><td className="scenario-empty" colSpan="5">No custom objects added. Load an S3 inventory above or add an object to build a scenario.</td></tr>
              ) : objects.map((item) => (
                <tr key={item.id}>
                  <td>
                    <input
                      aria-label="Object key"
                      value={item.key}
                      placeholder="archive/file.zip"
                      onChange={(event) => updateObject(item.id, "key", event.target.value)}
                    />
                  </td>
                  <td>
                    <input
                      aria-label="Object size in GiB"
                      type="number"
                      min="0"
                      step="any"
                      value={item.sizeGiB}
                      onChange={(event) => updateObject(item.id, "sizeGiB", event.target.value)}
                    />
                  </td>
                  <td>
                    <select
                      aria-label="Current storage class"
                      value={item.currentClass}
                      onChange={(event) => updateObject(item.id, "currentClass", event.target.value)}
                    >
                      {STORAGE_CLASSES.map((storageClass) => (
                        <option key={storageClass.value} value={storageClass.value}>{storageClass.label}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <select
                      aria-label="Proposed storage class"
                      value={item.targetClass}
                      onChange={(event) => updateObject(item.id, "targetClass", event.target.value)}
                    >
                      {STORAGE_CLASSES.map((storageClass) => (
                        <option key={storageClass.value} value={storageClass.value}>{storageClass.label}</option>
                      ))}
                    </select>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="sim-remove-button"
                      aria-label={`Remove ${item.key || "object"}`}
                      onClick={() => removeObject(item.id)}
                    >×</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

             <div className="rate-assumptions">
          <div>
            <h3>Pricing assumptions</h3>
            <p>{pricingLoading ? "Fetching current AWS rates…" : pricingInfo?.error || (pricingInfo ? `AWS rates for ${pricingInfo.location} · ${pricingInfo.currency}/GiB-month` : "Current AWS regional rates will load when inventory is loaded.")}</p>
            {pricingInfo?.source && <small>{pricingInfo.source} · AWS price list published {pricingInfo.published_at || "date unavailable"} · fetched {pricingInfo.fetched_at || "time unavailable"} · {pricingInfo.cache_status === "cached" ? "24-hour cache" : "freshly fetched"}</small>}
            {pricingInfo?.pricing_note && <small>{pricingInfo.pricing_note}</small>}
            <button type="button" className="sim-secondary-button" onClick={refreshPricing} disabled={pricingLoading || objects.length === 0}>
              {pricingLoading ? "Refreshing AWS rates…" : "Refresh AWS pricing"}
            </button>
          </div>
          {Array.from(new Set(objects.flatMap((item) => [item.currentClass, item.targetClass]).filter(Boolean))).sort().map((storageClass) => (
            <label key={storageClass}>
              <span>{storageClass.replaceAll("_", " ")} · USD/GiB-month</span>
              <input
                type="number"
                min="0"
                step="any"
                value={ratesByClass[storageClass] ?? ""}
                placeholder={pricingLoading ? "Loading AWS rate…" : "Enter USD per GiB-month"}
                onChange={(event) => {
                  setRatesByClass((current) => ({ ...current, [storageClass]: event.target.value }));
                  setResult(null);
                }}
              />
            </label>
          ))}
        </div>

   <div className="simulator-actions">
          {error && <p className="simulator-error" role="alert">{error}</p>}
          <button className="primary-button" type="submit" disabled={loading}>
            {loading ? "Calculating..." : "Calculate scenario →"}
          </button>
        </div>
      </form>

      {result && (
        <div className="simulation-results" aria-live="polite">
          <div className="results-title">
            <div>
              <p className="section-label">SCENARIO RESULTS</p>
              <h3>Cost comparison</h3>
            </div>
            <span className="simulation-tag">READ-ONLY</span>
          </div>

          {inventoryContext && (
            <div className="inventory-result-summary">
              <h4>Inventory scan · {inventoryContext.bucket}</h4>
              <p>
                {inventoryContext.inventory.object_count.toLocaleString()} objects ·
                {" "}{inventoryContext.inventory.pages_scanned} page(s) ·
                {" "}{(inventoryContext.inventory.total_size_bytes / (1024 ** 3)).toFixed(3)} GiB scanned
              </p>
              <p className={inventoryContext.inventory.scan_complete ? "inventory-complete" : "inventory-partial"}>
                {inventoryContext.review.warning}
              </p>
              {inventoryContext.analysis.recommendations.length > 0 && (
                <details>
                  <summary>Review {inventoryContext.analysis.recommendations.length} proposed transition(s)</summary>
                  <ul>
                    {inventoryContext.analysis.recommendations.map((item) => (
                      <li key={item.key}>
                        <strong>{item.key}</strong> · {item.current_storage_class} → {item.suggested_review}
                        {" "}· {item.age_days} days since last modification
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </div>
          )}

          <div className="result-cards">
            <article className="result-card">
              <span>Current monthly cost</span>
              <strong>{formatUsd(result.current.estimated_monthly_storage_cost_usd)}</strong>
            </article>
            <article className="result-card">
              <span>Projected monthly cost</span>
              <strong>{formatUsd(result.projected.estimated_monthly_storage_cost_usd)}</strong>
            </article>
            <article className="result-card result-highlight">
              <span>Estimated monthly net savings</span>
              <strong>{formatUsd(comparison.estimated_monthly_net_savings_usd)}</strong>
              <small>{comparison.estimated_savings_percent === null ? "Percentage unavailable" : `${comparison.estimated_savings_percent}% vs current cost`}</small>
            </article>
          </div>

          <div className="class-breakdown">
            <h4>Storage-class cost breakdown</h4>
            <div className="scenario-table-wrap">
              <table className="scenario-table breakdown-table">
                <thead>
                  <tr>
                    <th>Storage class</th>
                    <th>Current objects</th>
                    <th>Current monthly cost</th>
                    <th>Projected objects</th>
                    <th>Projected monthly cost</th>
                  </tr>
                </thead>
                <tbody>
                  {Array.from(new Set([
                    ...Object.keys(result.current.storage_classes),
                    ...Object.keys(result.projected.storage_classes),
                  ])).sort().map((storageClass) => {
                    const currentClass = result.current.storage_classes[storageClass];
                    const projectedClass = result.projected.storage_classes[storageClass];
                    return (
                      <tr key={storageClass}>
                        <td>{storageClass}</td>
                        <td>{currentClass?.object_count ?? 0}</td>
                        <td>{formatUsd(currentClass?.estimated_monthly_storage_cost_usd)}</td>
                        <td>{projectedClass?.object_count ?? 0}</td>
                        <td>{formatUsd(projectedClass?.estimated_monthly_storage_cost_usd)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>

          <div className="result-footnote">
            <span>Annual net savings: <strong>{formatUsd(comparison.estimated_annual_net_savings_usd)}</strong></span>
            <span>{comparison.changed_object_count} proposed transition(s)</span>
          </div>

          {comparison.status !== "complete" && (
            <p className="simulator-warning">
              Some rates are missing. Add rates for every storage class used to calculate a complete comparison.
            </p>
          )}
          <p className="simulator-disclaimer">
            Estimates include storage capacity only. Retrieval, requests, transfer, minimum-duration charges,
            minimum billable sizes, replication and taxes are excluded. Validate access patterns before acting.
          </p>
        </div>
      )}
    </section>
  );
}
