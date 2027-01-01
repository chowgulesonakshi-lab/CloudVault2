import { useCallback, useEffect, useMemo, useState } from "react";
import axios from "axios";
import SavingsSimulator from "./SavingsSimulator";

const API_BASE = import.meta.env.DEV ? "" : (import.meta.env.VITE_API_URL || "https://cloudvault2-api.onrender.com").replace(/\/+$/, "").replace(/\/api$/i, "");
const API_URL = API_BASE ? `${API_BASE}/api` : "/api";
const GIB = 1024 ** 3;

const NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: "⌂" },
  { id: "buckets", label: "Bucket analysis", icon: "▤" },
  { id: "optimization", label: "Optimization", icon: "✧" },
  { id: "simulator", label: "Savings simulator", icon: "▦" },
  { id: "lifecycle", label: "Lifecycle intelligence", icon: "◷" },
];

const DEMO_OBJECTS = {
  "campus-archive-demo": [
    { key: "exports/2024/annual-report.zip", size_bytes: 1073741824, last_modified: "2026-03-18T09:20:00Z", storage_class: "STANDARD" },
    { key: "media/event-recordings.tar", size_bytes: 1610612736, last_modified: "2026-05-29T14:10:00Z", storage_class: "STANDARD" },
    { key: "backups/legacy-snapshot.bin", size_bytes: 536870912, last_modified: "2025-11-23T07:45:00Z", storage_class: "GLACIER" },
    { key: "reports/semester-results.csv", size_bytes: 5242880, last_modified: "2026-12-12T11:30:00Z", storage_class: "STANDARD" },
    { key: "images/campus-map.png", size_bytes: 8388608, last_modified: "2026-10-02T16:05:00Z", storage_class: "STANDARD_IA" },
    { key: "documents/policy-handbook.pdf", size_bytes: 2097152, last_modified: "2026-09-14T10:00:00Z", storage_class: "STANDARD" },
  ],
  "application-assets-demo": [
    { key: "web/hero-banner.webp", size_bytes: 3145728, last_modified: "2026-12-20T08:00:00Z", storage_class: "STANDARD" },
    { key: "web/product-catalog.json", size_bytes: 786432, last_modified: "2026-12-19T13:25:00Z", storage_class: "STANDARD" },
    { key: "media/tutorial-video.mp4", size_bytes: 734003200, last_modified: "2026-08-11T12:15:00Z", storage_class: "STANDARD_IA" },
    { key: "logs/2026/09/access.log.gz", size_bytes: 12582912, last_modified: "2026-09-30T23:59:00Z", storage_class: "GLACIER" },
  ],
};

const buildDemoLifecycle = (bucketName) => {
  if (bucketName === "campus-archive-demo") {
    return { bucket: bucketName, analysis: {
      rule_count: 2, enabled_rule_count: 1, disabled_rule_count: 1, recommendation_count: 2,
      recommendations: [
        { rule_id: "archive-after-90-days", code: "disabled_rule", severity: "warning", message: "A lifecycle rule is currently disabled.", suggestion: "Review whether the rule is still required and whether its status is intentional." },
        { rule_id: "old-uploads", code: "transition_without_expiration", severity: "info", message: "A transition is configured without an expiration action.", suggestion: "Confirm whether long-term retention is intentional and document the retention requirement." }
      ]
    } };
  }
  return { bucket: bucketName, analysis: {
    rule_count: 0, enabled_rule_count: 0, disabled_rule_count: 0, recommendation_count: 1,
    recommendations: [
      { rule_id: null, code: "no_lifecycle_configuration", severity: "warning", message: "This demo bucket has no lifecycle rules configured.", suggestion: "Review data retention, recovery needs and storage costs before designing lifecycle policies." }
    ]
  } };
};

const formatBytes = (bytes) => {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / (1024 ** index)).toFixed(2)} ${units[index]}`;
};

const getObjectSuggestion = (item) => {
  const key = (item.key || "").toLowerCase();
  const extension = key.includes(".") ? key.split(".").pop() : "";

  if (["zip", "tar", "gz", "7z", "rar"].includes(extension)) {
    return {
      title: "Review this file as a long-term archive",
      detail: "Check whether it is still downloaded regularly. If it is mainly kept for reference, compare an archive storage option and make sure the restore time is acceptable."
    };
  }
  if (["mp4", "mov", "mkv", "avi", "mp3", "wav"].includes(extension)) {
    return {
      title: "Check how often this recording is replayed",
      detail: "Review playback and download history. If it is rarely replayed, compare a colder storage option, but confirm that the time needed to restore it will work."
    };
  }
  if (["pdf", "doc", "docx", "txt", "rtf"].includes(extension)) {
    return {
      title: "Confirm whether this document is still in regular use",
      detail: "Check whether people or applications still open it. If it is referenced often, keep it readily available; consider Standard-IA only when access records show infrequent reads."
    };
  }
  if (["csv", "json", "parquet", "avro", "orc"].includes(extension)) {
    return {
      title: "Check whether reports or jobs still read this data",
      detail: "Review query, download or job history before changing its storage. If reads are rare, compare a lower-cost option against the time and cost of retrieving it."
    };
  }
  return {
    title: "Check this object's actual access pattern",
    detail: "Its size and last-modified date make it worth reviewing, but neither tells us how often it is opened. Use access logs before choosing a different storage class."
  };
};

const buildDemoScan = (bucketName) => {
  const objects = DEMO_OBJECTS[bucketName] || [];
  const now = Date.now();
  const storageClasses = {};
  const recommendations = [];
  let totalSizeBytes = 0;
  let candidateSizeBytes = 0;

  for (const item of objects) {
    const storageClass = (item.storage_class || "STANDARD").toUpperCase();
    if (!storageClasses[storageClass]) {
      storageClasses[storageClass] = { object_count: 0, size_bytes: 0 };
    }
    storageClasses[storageClass].object_count += 1;
    storageClasses[storageClass].size_bytes += item.size_bytes || 0;
    totalSizeBytes += item.size_bytes || 0;

    const ageDays = item.last_modified
      ? Math.floor((now - new Date(item.last_modified).getTime()) / 86400000)
      : 0;
    if (
      storageClass !== "STANDARD" ||
      (item.size_bytes || 0) < 128 * 1024 ||
      ageDays < 90
    ) continue;

    recommendations.push({
      key: item.key,
      size_bytes: item.size_bytes,
      age_days: ageDays,
      current_storage_class: "STANDARD",
      suggested_review: "STANDARD_IA",
      reason: `Object has not been modified for at least 90 days and is larger than 128 KiB. Review access patterns before considering a transition.`,
      estimated_monthly_savings_usd: null,
      savings_status: "missing_storage_class_rates",
      caveat: "Last-modified age is not access history. Confirm retrieval frequency, minimum storage duration and request costs before changing storage class."
    });
    candidateSizeBytes += item.size_bytes || 0;
  }

  return {
    bucket: bucketName,
    inventory: {
      object_count: objects.length,
      total_size_bytes: totalSizeBytes,
      pages_scanned: 1,
      scan_complete: true,
      limit_reached: false
    },
    analysis: {
      scope: "demo_inventory",
      object_count: objects.length,
      total_size_bytes: totalSizeBytes,
      storage_classes: storageClasses,
      recommendation_count: recommendations.length,
      recommendations,
      optimization_summary: {
        candidate_count: recommendations.length,
        candidate_size_bytes: candidateSizeBytes,
        candidates_with_savings_estimates: 0,
        candidates_without_savings_estimates: recommendations.length,
        estimated_monthly_savings_usd: null,
        estimated_annual_savings_usd: null,
        savings_estimate_status: "missing_candidate_rates",
        target_storage_class: "STANDARD_IA",
        execution_mode: "manual_review_only"
      },
      assumptions: [
        "Demo analysis uses only the simulated objects displayed in Bucket Analysis.",
        "Last-modified age is a review signal, not proof of infrequent access.",
        "No AWS objects or storage classes are modified."
      ]
    }
  };
};

function MetricCard({ icon, label, value, detail, tone = "violet" }) {
  return (
    <article className="metric-card">
      <div className={`metric-icon ${tone}`}>{icon}</div>
      <div className="metric-copy">
        <span>{label}</span>
        <strong>{value}</strong>
        <small>{detail}</small>
      </div>
    </article>
  );
}

function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [buckets, setBuckets] = useState([]);
  const [selectedBucket, setSelectedBucket] = useState("");
  const [scan, setScan] = useState(null);
  const [lifecycle, setLifecycle] = useState(null);
  const [apiState, setApiState] = useState("checking");
  const [loadingBuckets, setLoadingBuckets] = useState(false);
  const [loadingScan, setLoadingScan] = useState(false);
  const [loadingLifecycle, setLoadingLifecycle] = useState(false);
  const [error, setError] = useState("");
  const [demoMode, setDemoMode] = useState(false);
  const [expandedBucket, setExpandedBucket] = useState("");
  const [bucketObjects, setBucketObjects] = useState([]);
  const [loadingObjects, setLoadingObjects] = useState(false);
  const [objectsTruncated, setObjectsTruncated] = useState(false);

  const selectedBucketData = useMemo(
    () => buckets.find((bucket) => bucket.name === selectedBucket),
    [buckets, selectedBucket]
  );

  const inspectBucket = useCallback(async (bucketName) => {
    if (expandedBucket === bucketName) {
      setExpandedBucket("");
      return;
    }
    setSelectedBucket(bucketName);
    setExpandedBucket(bucketName);
    setBucketObjects([]);
    setObjectsTruncated(false);
    setLoadingObjects(true);
    setError("");
    try {
      if (demoMode) {
        setBucketObjects(DEMO_OBJECTS[bucketName] || []);
        setObjectsTruncated(false);
        return;
      }
      const response = await axios.get(
        `${API_URL}/aws/s3/buckets/${encodeURIComponent(bucketName)}/objects`,
        { params: { max_keys: 100 } }
      );
      setBucketObjects(response.data.objects || []);
      setObjectsTruncated(Boolean(response.data.is_truncated));
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Could not load this bucket's object metadata.");
      setExpandedBucket("");
    } finally {
      setLoadingObjects(false);
    }
  }, [demoMode, expandedBucket]);

  const loadBuckets = useCallback(async () => {
    setLoadingBuckets(true);
    setError("");
    try {
      const response = await axios.get(`${API_URL}/aws/s3/buckets`);
      const available = response.data.buckets || [];
      setBuckets(available);
      setSelectedBucket((current) =>
        available.some((bucket) => bucket.name === current) ? current : available[0]?.name || ""
      );
      setApiState("online");
      if (!available.length) {
        setScan(null);
        setLifecycle(null);
      }
    } catch (requestError) {
      setApiState("offline");
      setError(requestError.response?.data?.error || "Could not reach AWS S3. Check the backend, AWS credentials and IAM permissions.");
    } finally {
      setLoadingBuckets(false);
    }
  }, []);

  const runStorageScan = useCallback(async () => {
    if (!selectedBucket) return;
    setLoadingScan(true);
    setError("");
    setScan(null);
    setLifecycle(null);
    try {
      if (demoMode) {
        setScan(buildDemoScan(selectedBucket));
        return;
      }
      const response = await axios.get(
        `${API_URL}/aws/s3/buckets/${encodeURIComponent(selectedBucket)}/full-storage-analysis`,
        { params: { max_objects: 5000, candidate_age_days: 90 } }
      );
      setScan(response.data);
      setApiState("online");
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Storage inventory scan failed.");
    } finally {
      setLoadingScan(false);
    }
  }, [selectedBucket, demoMode]);

  const loadLifecycle = useCallback(async () => {
    if (!selectedBucket) return;
    if (demoMode) {
      setLifecycle(buildDemoLifecycle(selectedBucket));
      return;
    }
    setLoadingLifecycle(true);
    setError("");
    try {
      const response = await axios.get(
        `${API_URL}/aws/s3/buckets/${encodeURIComponent(selectedBucket)}/lifecycle-analysis`
      );
      setLifecycle(response.data);
    } catch (requestError) {
      setError(requestError.response?.data?.error || "Lifecycle policy analysis failed.");
    } finally {
      setLoadingLifecycle(false);
    }
  }, [selectedBucket, demoMode]);

  useEffect(() => {
    loadBuckets();
  }, [loadBuckets]);

  useEffect(() => {
    if (demoMode) {
      if (selectedBucket) {
        setScan(buildDemoScan(selectedBucket));
        setLifecycle(buildDemoLifecycle(selectedBucket));
      } else {
        setScan(null);
        setLifecycle(null);
      }
      return;
    }
    setScan(null);
    setLifecycle(null);
  }, [selectedBucket, demoMode]);

  const analysis = scan?.analysis;
  const inventory = scan?.inventory;
  const optimization = analysis?.optimization_summary;
  const storageClasses = analysis?.storage_classes || {};
  const bucketCount = buckets.length;
  const enableDemoMode = () => {
    setDemoMode(true); setError(""); setApiState("demo");
    const demoBuckets = [{ name: "campus-archive-demo", created_at: "2025-02-14T10:00:00Z" }, { name: "application-assets-demo", created_at: "2025-06-03T08:30:00Z" }];
    setBuckets(demoBuckets); setSelectedBucket(demoBuckets[0].name);
    setScan(buildDemoScan(demoBuckets[0].name));
    setLifecycle(buildDemoLifecycle(demoBuckets[0].name));
  };
  const exitDemoMode = () => { setDemoMode(false); setScan(null); setLifecycle(null); setBuckets([]); setSelectedBucket(""); setApiState("checking"); loadBuckets(); };

  const renderLifecycle = () => (
    <section className="panel">
      <div className="panel-heading">
        <div>
          <p className="eyebrow">READ-ONLY POLICY REVIEW</p>
          <h2>Lifecycle intelligence</h2>
          <p>Review the retention, transition and expiration rules configured for one S3 bucket.</p>
          <label className="lifecycle-bucket-picker">Bucket
            <select value={selectedBucket} onChange={(event) => setSelectedBucket(event.target.value)} disabled={buckets.length === 0}>
              {buckets.map((bucket) => <option key={bucket.name} value={bucket.name}>{bucket.name}</option>)}
            </select>
          </label>
        </div>
        <button className="button button-primary" onClick={loadLifecycle} disabled={!selectedBucket || loadingLifecycle}>
          {loadingLifecycle ? "Analyzing…" : "Analyze lifecycle rules"}
        </button>
      </div>
      {!lifecycle ? (
        <div className="empty-state"><span className="empty-symbol">◷</span><h3>No lifecycle analysis loaded</h3><p>Select a bucket and run the read-only analysis.</p></div>
      ) : (
        <>
          <div className="mini-metrics">
            <div><span>Total rules</span><strong>{lifecycle.analysis.rule_count}</strong></div>
            <div><span>Enabled</span><strong>{lifecycle.analysis.enabled_rule_count}</strong></div>
            <div><span>Disabled</span><strong>{lifecycle.analysis.disabled_rule_count}</strong></div>
            <div><span>Review findings</span><strong>{lifecycle.analysis.recommendation_count}</strong></div>
          </div>
          {lifecycle.analysis.recommendations.length === 0 ? (
            <p className="success-note">No lifecycle review findings were returned for this configuration.</p>
          ) : (
            <div className="finding-list">
              {lifecycle.analysis.recommendations.map((item, index) => (
                <article className="finding" key={`${item.rule_id || "bucket"}-${item.code}-${index}`}>
                  <span className={`severity severity-${item.severity}`}>{item.severity}</span>
                  <div><strong>{item.message}</strong><p>{item.suggestion}</p><small>{item.rule_id ? `Rule: ${item.rule_id}` : "Bucket-level finding"}</small></div>
                </article>
              ))}
            </div>
          )}
          <p className="disclaimer">Analysis is advisory. It does not evaluate object access frequency or retention obligations and does not modify S3.</p>
        </>
      )}
    </section>
  );

  const renderBucketTable = () => {
    const visibleClassSummary = bucketObjects.reduce((summary, item) => {
      const storageClass = item.storage_class || "STANDARD";
      summary[storageClass] = (summary[storageClass] || 0) + 1;
      return summary;
    }, {});
    const visibleBytes = bucketObjects.reduce((total, item) => total + (item.size_bytes || 0), 0);

    return (
      <section className="panel">
        <div className="panel-heading">
          <div><p className="eyebrow">AWS ACCOUNT</p><h2>Your S3 buckets</h2><p>Select Inspect to open a bucket's object metadata. Object contents are never downloaded.</p></div>
          {!demoMode && <button className="button button-quiet" onClick={loadBuckets} disabled={loadingBuckets}>{loadingBuckets ? "Refreshing…" : "↻ Refresh"}</button>}
        </div>
        {buckets.length === 0 ? (
          <div className="empty-state"><span className="empty-symbol">▤</span><h3>No buckets available</h3><p>Connect an AWS identity with permission to list S3 buckets.</p></div>
        ) : (
          <div className="bucket-list">
            {buckets.map((bucket) => (
              <div className={`bucket-entry ${expandedBucket === bucket.name ? "expanded" : ""}`} key={bucket.name}>
                <div className={`bucket-row ${selectedBucket === bucket.name ? "selected" : ""}`}>
                  <span className="bucket-glyph">▤</span>
                  <span className="bucket-name"><strong>{bucket.name}</strong><small>Created {bucket.created_at ? new Date(bucket.created_at).toLocaleDateString() : "date unavailable"}</small></span>
                  <button className="bucket-inspect" onClick={() => inspectBucket(bucket.name)} aria-expanded={expandedBucket === bucket.name}>
                    {expandedBucket === bucket.name ? "Close details ↑" : "Inspect →"}
                  </button>
                </div>
                {expandedBucket === bucket.name && (
                  <div className="bucket-detail">
                    <div className="bucket-detail-heading">
                      <div><span className="eyebrow">BUCKET CONTENTS</span><h3>{bucket.name}</h3><p>{demoMode ? "Simulated example objects" : "Object metadata returned by AWS S3"}</p></div>
                      <span className="scope-pill">{loadingObjects ? "Loading…" : `${bucketObjects.length} object(s) shown`}</span>
                    </div>
                    {loadingObjects ? (
                      <div className="bucket-loading">Loading object metadata…</div>
                    ) : (
                      <>
                        <div className="bucket-summary">
                          <div><span>Objects shown</span><strong>{bucketObjects.length}</strong></div>
                          <div><span>Visible storage</span><strong>{formatBytes(visibleBytes)}</strong></div>
                          <div><span>Storage classes</span><strong>{Object.keys(visibleClassSummary).length}</strong></div>
                        </div>
                        {bucketObjects.length === 0 ? (
                          <div className="bucket-loading">No objects were returned for this bucket.</div>
                        ) : (
                          <>
                            <div className="bucket-class-chips">
                              {Object.entries(visibleClassSummary).map(([name, count]) => <span key={name}>{name.replaceAll("_", " ")} <b>{count}</b></span>)}
                            </div>
                            <div className="object-table-wrap">
                              <table className="object-table">
                                <thead><tr><th>Object key</th><th>Size</th><th>Storage class</th><th>Last modified</th></tr></thead>
                                <tbody>
                                  {bucketObjects.map((item) => (
                                    <tr key={item.key}>
                                      <td title={item.key}>{item.key}</td>
                                      <td>{formatBytes(item.size_bytes)}</td>
                                      <td><span className="object-class">{(item.storage_class || "STANDARD").replaceAll("_", " ")}</span></td>
                                      <td>{item.last_modified ? new Date(item.last_modified).toLocaleString() : "—"}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                            <p className="bucket-detail-note">{objectsTruncated ? "Showing the first 100 objects. This bucket has more objects; pagination will be added as a separate improvement." : "This view uses object metadata only. File contents are not opened or downloaded."}</p>
                          </>
                        )}
                      </>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    );
  };

  const renderOverview = () => (
    <>
      <section className="welcome-panel">
        <div className="welcome-copy">
          <span className="welcome-tag"><i /> CLOUD STORAGE INTELLIGENCE</span>
          <h1>Understand your storage.<br /><em>Control your costs.</em></h1>
          <p>Analyze AWS S3 inventory, uncover optimization opportunities, and model potential savings before making changes.</p>
          <div className="welcome-actions">
            <button className="button button-primary" onClick={runStorageScan} disabled={!selectedBucket || loadingScan}>{loadingScan ? "Scanning inventory…" : "Analyze selected bucket ↗"}</button>
            <button className="button button-outline" onClick={() => setActiveTab("buckets")}>Explore buckets</button>
          </div>
        </div>
        <div className="orbital-art" aria-hidden="true"><div className="orbit orbit-one" /><div className="orbit orbit-two" /><div className="storage-core"><span>☁</span><strong>S3</strong><small>STORAGE</small></div><div className="orbit-node node-a">↗</div><div className="orbit-node node-b">▥</div><div className="orbit-node node-c">◈</div></div>
      </section>

      <div className="metric-grid">
        <MetricCard icon="▤" label="S3 buckets" value={bucketCount} detail="Visible to configured AWS identity" />
        <MetricCard icon="▦" label="Scanned objects" value={inventory ? inventory.object_count.toLocaleString() : "—"} detail={inventory ? (inventory.scan_complete ? "Complete scan" : "Partial scan · limit reached") : "Run an inventory scan"} tone="blue" />
        <MetricCard icon="◈" label="Storage footprint" value={inventory ? formatBytes(inventory.total_size_bytes) : "—"} detail={inventory ? "From scanned object metadata" : "Awaiting inventory"} tone="amber" />
        <MetricCard icon="↘" label="Review candidates" value={optimization ? optimization.recommendation_count : "—"} detail={optimization ? "Flagged for manual review" : "Run an inventory analysis"} tone="green" />
      </div>

      <div className="content-grid">
        <section className="panel overview-panel">
          <div className="panel-heading"><div><p className="eyebrow">INVENTORY SNAPSHOT</p><h2>Storage overview</h2><p>{scan ? `${scan.bucket} · ${inventory.pages_scanned} page(s) scanned` : "Your bucket metrics will appear after a scan."}</p></div><span className={`scope-pill ${inventory?.scan_complete ? "complete" : ""}`}>{inventory ? (inventory.scan_complete ? "Complete" : "Partial") : "Not scanned"}</span></div>
          {analysis ? (
            <>
              <div className="storage-total"><strong>{formatBytes(inventory.total_size_bytes)}</strong><span>{inventory.object_count.toLocaleString()} objects scanned</span></div>
              <div className="class-bars">
                {Object.entries(storageClasses).map(([name, item]) => {
                  const share = inventory.total_size_bytes ? (item.size_bytes / inventory.total_size_bytes) * 100 : 0;
                  return <div className="class-bar-row" key={name}><div><span>{name.replaceAll("_", " ")}</span><strong>{formatBytes(item.size_bytes)}</strong></div><div className="bar-track"><span style={{ width: `${share}%` }} /></div><small>{share.toFixed(1)}% · {item.object_count} objects</small></div>;
                })}
              </div>
              <div className="panel-footnote">This is a bounded inventory snapshot, not a historical usage chart. {inventory.scan_complete ? "The requested bucket scan completed." : "The scan reached its object limit; figures cover only the scanned subset."}</div>
            </>
          ) : <div className="empty-state compact"><span className="empty-symbol">▥</span><h3>Inventory not loaded</h3><p>Choose a bucket, then analyze it to populate real storage metrics.</p></div>}
        </section>

        <section className="panel intelligence-panel">
          <div className="panel-heading"><div><p className="eyebrow">ANALYSIS TOOLS</p><h2>Storage intelligence</h2></div><span className="live-indicator"><i /> READ ONLY</span></div>
          <button className="tool-row" onClick={() => { setActiveTab("lifecycle"); loadLifecycle(); }}><span className="tool-icon green">◷</span><span><strong>Lifecycle policy analysis</strong><small>Review existing rules and gaps</small></span><b>→</b></button>
          <button className="tool-row" onClick={() => setActiveTab("optimization")}><span className="tool-icon purple">✧</span><span><strong>Storage optimization</strong><small>{analysis ? `${analysis.recommendation_count} review candidates found` : "Identify objects for review"}</small></span><b>→</b></button>
          <button className="tool-row" onClick={() => setActiveTab("simulator")}><span className="tool-icon amber">▦</span><span><strong>Savings simulation</strong><small>Compare hypothetical storage classes</small></span><b>→</b></button>
          <button className="tool-row" onClick={() => setActiveTab("buckets")}><span className="tool-icon blue">▤</span><span><strong>Bucket inventory</strong><small>Explore buckets and object metadata</small></span><b>→</b></button>
          <div className="insight-callout"><span>KEY INSIGHT</span><strong>{optimization ? `${optimization.candidate_count} object(s) are review candidates.` : "Start with a bounded S3 inventory scan."}</strong><p>{optimization ? "Last-modified age is not proof of infrequent access. Validate retrieval patterns before any transition." : "CloudVault reports only data returned by AWS. No object is moved or modified."}</p></div>
        </section>
      </div>
      {renderBucketTable()}
    </>
  );

  const renderOptimization = () => (
    <section className="panel">
      <div className="panel-heading"><div><p className="eyebrow">MANUAL REVIEW ONLY</p><h2>Storage optimization</h2><p>Review object-level candidates from the selected bucket's bounded inventory scan.</p></div><button className="button button-primary" onClick={runStorageScan} disabled={!selectedBucket || loadingScan}>{loadingScan ? "Analyzing…" : demoMode ? "Analyze demo inventory" : "Run inventory scan"}</button></div>
      {!analysis ? <div className="empty-state"><span className="empty-symbol">✧</span><h3>No optimization analysis yet</h3><p>Run an inventory scan to identify review candidates.</p></div> : <>
        <div className="mini-metrics"><div><span>Review candidates</span><strong>{analysis.recommendation_count}</strong></div><div><span>Candidate storage</span><strong>{formatBytes(optimization.candidate_size_bytes)}</strong></div></div>
        <div className="candidate-list">{analysis.recommendations.map((item) => <article className="candidate-card" key={item.key}>
          <div className="candidate-card-heading"><strong>{item.key}</strong><span className="candidate-review-tag">REVIEW SUGGESTED</span></div>
          <div className="candidate-card-meta"><span>{item.current_storage_class || "STANDARD"}</span><span>{formatBytes(item.size_bytes)}</span><span>{item.age_days} days since last modification</span></div>
          <div className="candidate-guidance">
            <span className="candidate-section-label">SUGGESTED ACTION</span>
            <strong>{getObjectSuggestion(item).title}</strong>
            <p>{getObjectSuggestion(item).detail}</p>
          </div>
          <details className="candidate-disclosure">
            <summary>Why we're suggesting this</summary>
            <p>{item.reason || "This file is relatively large and has not been modified for a while. That makes it worth reviewing, but it does not tell us how often the file is opened."}</p>
          </details>
          <details className="candidate-disclosure candidate-disclosure-caution">
            <summary>Before changing it</summary>
            <p>{item.caveat || "Check how often the file is accessed and whether quick retrieval matters. Standard-IA may add retrieval charges."}</p>
          </details>
        </article>)}</div>
        <p className="disclaimer">{demoMode ? "Demo results use the same simulated objects shown in Bucket Analysis. Last-modified age is a review signal, not proof of infrequent access. Confirm access patterns before changing storage class." : "These are review candidates, not automatic instructions to change storage class. Last-modified age does not reveal access frequency; confirm access patterns before acting."}</p>
      </>}
    </section>
  );

  return (
    <div className="dashboard-shell">
      <aside className="sidebar">
        <a className="brand-lockup" href="#" onClick={(event) => { event.preventDefault(); setActiveTab("overview"); }}><span className="brand-mark">☁</span><span><strong>CloudVault <b>2</b></strong><small>S3 STORAGE INTELLIGENCE</small></span></a>
        <div className="nav-caption">WORKSPACE</div>
        <nav>{NAV_ITEMS.map((item) => <button key={item.id} className={activeTab === item.id ? "nav-item active" : "nav-item"} onClick={() => setActiveTab(item.id)}><span>{item.icon}</span>{item.label}</button>)}</nav>
        <div className="sidebar-bottom"><div className="aws-mark">POWERED BY <strong>aws</strong></div><div className="connection-card"><span className={`connection-dot ${apiState}`} /><div><strong>{apiState === "demo" ? "Demo environment" : apiState === "online" ? "API connected" : apiState === "checking" ? "Checking API" : "API unavailable"}</strong><small>{bucketCount} bucket(s) visible</small></div></div></div>
      </aside>

      <main className="dashboard-main">
        <header className="topbar"><div><span className="breadcrumb">CloudVault 2</span><span className="breadcrumb-divider">/</span><strong>{NAV_ITEMS.find((item) => item.id === activeTab)?.label}</strong></div><div className="topbar-actions">{demoMode && <span className="demo-status">SIMULATED DATA</span>}<button className="button button-outline demo-toggle" onClick={demoMode ? exitDemoMode : enableDemoMode}>{demoMode ? "Exit demo" : "Try demo"}</button><span className="region-label">{selectedBucketData?.name || "No bucket selected"}</span><button className="avatar" aria-label="Profile">S</button></div></header>
        <div className="page-content">
          {demoMode && <div className="demo-banner"><strong>Demo environment</strong><span>All bucket names, object counts, recommendations and savings shown are simulated examples. No AWS account is connected or changed.</span></div>}
          {error && <div className="error-banner" role="alert"><span>!</span>{error}<button onClick={() => setError("")} aria-label="Dismiss error">×</button></div>}
          {activeTab === "overview" && renderOverview()}
          {activeTab === "buckets" && renderBucketTable()}
          {activeTab === "optimization" && renderOptimization()}
          {activeTab === "simulator" && <SavingsSimulator demoMode={demoMode} selectedBucket={selectedBucket} demoObjects={DEMO_OBJECTS[selectedBucket] || []} />}
          {activeTab === "lifecycle" && renderLifecycle()}
        </div>
        <footer className="dashboard-footer"><span>CloudVault 2 · AWS S3 Storage Intelligence</span><span>Read-only analysis · No automatic AWS changes</span></footer>
      </main>
    </div>
  );
}

export default App;
