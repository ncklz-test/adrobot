import { useEffect, useState } from "react";
import { useParams } from "react-router";
import {
  ApiError,
  addOffer,
  type CampaignState,
  cancelStream,
  errorMessage,
  fetchCampaign,
  getCampaign,
  type OfferState,
  offerLabel,
  pinOffer,
  pushStream,
  removeOffer,
  restoreOffer,
  type StreamState,
} from "../api";
import { OfferSearch } from "../components/OfferSearch";

/** Runs a stream request; resolves to true when the stream was replaced by the response. */
type Mutate = (streamId: number, action: () => Promise<StreamState>) => Promise<boolean>;

export function CampaignEditor() {
  const campaignId = Number(useParams().id);
  const [campaign, setCampaign] = useState<CampaignState | null>(null);
  const [status, setStatus] = useState<"loading" | "missing" | "ready" | "failed">("loading");
  const [error, setError] = useState<string | null>(null);
  const [fetching, setFetching] = useState(false);
  const [busy, setBusy] = useState<ReadonlySet<number>>(new Set());
  const [streamErrors, setStreamErrors] = useState<Partial<Record<number, string>>>({});

  useEffect(() => {
    let ignore = false;
    setStatus("loading");
    setCampaign(null);
    setError(null);
    getCampaign(campaignId).then(
      (loaded) => {
        if (ignore) return;
        setCampaign(loaded);
        setStatus("ready");
      },
      (err: unknown) => {
        if (ignore) return;
        if (err instanceof ApiError && err.status === 404) {
          setStatus("missing");
        } else {
          setError(errorMessage(err));
          setStatus("failed");
        }
      },
    );
    return () => {
      ignore = true;
    };
  }, [campaignId]);

  async function handleFetch() {
    const dirty = campaign?.streams.some((stream) => stream.dirty) ?? false;
    if (dirty && !window.confirm("Unpublished changes will be lost. Fetch anyway?")) return;
    setFetching(true);
    setError(null);
    try {
      setCampaign(await fetchCampaign(campaignId));
      setStatus("ready");
      setStreamErrors({});
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setFetching(false);
    }
  }

  const mutate: Mutate = async (streamId, action) => {
    setBusy((ids) => new Set(ids).add(streamId));
    setStreamErrors((errors) => ({ ...errors, [streamId]: undefined }));
    try {
      const updated = await action();
      setCampaign(
        (current) =>
          current && {
            ...current,
            streams: current.streams.map((stream) => (stream.id === streamId ? updated : stream)),
          },
      );
      return true;
    } catch (err) {
      setStreamErrors((errors) => ({ ...errors, [streamId]: errorMessage(err) }));
      return false;
    } finally {
      setBusy((ids) => {
        const next = new Set(ids);
        next.delete(streamId);
        return next;
      });
    }
  };

  if (status === "loading") {
    return <p className="muted">Loading…</p>;
  }

  return (
    <section className="page">
      <header className="editor-head">
        <div>
          <h1>{campaign ? campaign.name : `Campaign #${campaignId}`}</h1>
          {campaign && (
            <p className="muted">
              #{campaign.id} · {campaign.alias}
            </p>
          )}
        </div>
        <div className="toolbar">
          <button type="button" onClick={handleFetch} disabled={fetching}>
            Fetch streams from KT
          </button>
          {campaign?.keitaro_admin_url && (
            <a
              className="button"
              href={campaign.keitaro_admin_url}
              target="_blank"
              rel="noreferrer"
            >
              View in KT
            </a>
          )}
        </div>
      </header>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
      {status === "missing" && !campaign && (
        <p className="notice">This campaign has not been loaded yet.</p>
      )}
      {campaign && (
        <table className="table streams">
          <thead>
            <tr>
              <th scope="col">Offer</th>
              <th scope="col" className="share">
                Share
              </th>
              <th scope="col" className="actions">
                Actions
              </th>
            </tr>
          </thead>
          {campaign.streams.map((stream) => (
            <StreamRows
              key={stream.id}
              stream={stream}
              busy={busy.has(stream.id)}
              error={streamErrors[stream.id]}
              mutate={mutate}
            />
          ))}
        </table>
      )}
    </section>
  );
}

interface StreamRowsProps {
  stream: StreamState;
  busy: boolean;
  error: string | undefined;
  mutate: Mutate;
}

function StreamRows({ stream, busy, error, mutate }: StreamRowsProps) {
  const [offerToAdd, setOfferToAdd] = useState<number | null>(null);
  const [searchKey, setSearchKey] = useState(0);
  const run = (action: () => Promise<StreamState>) => mutate(stream.id, action);

  async function handleAdd() {
    if (offerToAdd === null) return;
    if (await run(() => addOffer(stream.id, offerToAdd))) {
      setOfferToAdd(null);
      setSearchKey((key) => key + 1);
    }
  }

  return (
    <tbody className={stream.dirty ? "stream dirty" : "stream"}>
      <tr className="stream-head">
        <th scope="rowgroup" colSpan={2}>
          <span className="stream-title">{`Stream: ${stream.name} (#${stream.position})`}</span>{" "}
          <span className="muted small">{`${stream.type}, stream_id ${stream.id}`}</span>
        </th>
        <td className="actions">
          {stream.dirty && (
            <>
              <button
                type="button"
                className="primary"
                disabled={busy}
                onClick={() => run(() => pushStream(stream.id))}
              >
                Push to KT
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => run(() => cancelStream(stream.id))}
              >
                Cancel
              </button>
            </>
          )}
        </td>
      </tr>
      {error && (
        <tr>
          <td colSpan={3}>
            <div className="alert" role="alert">
              {error}
            </div>
          </td>
        </tr>
      )}
      {stream.has_offers &&
        stream.offers.map((offer) => (
          <OfferRow key={offer.id} streamId={stream.id} offer={offer} busy={busy} run={run} />
        ))}
      {stream.has_offers && (
        <tr className="add-row">
          <td colSpan={3}>
            <div className="add">
              <OfferSearch key={searchKey} label="Offer to add" onChange={setOfferToAdd} />
              <button type="button" disabled={busy || offerToAdd === null} onClick={handleAdd}>
                Add
              </button>
            </div>
          </td>
        </tr>
      )}
    </tbody>
  );
}

interface OfferRowProps {
  streamId: number;
  offer: OfferState;
  busy: boolean;
  run: (action: () => Promise<StreamState>) => Promise<boolean>;
}

function OfferRow({ streamId, offer, busy, run }: OfferRowProps) {
  const removed = offer.status === "removed";
  const label =
    offerLabel(offer) +
    (removed ? " (removed)" : "") +
    (offer.state === "disabled" ? " (disabled)" : "");

  return (
    <tr className={removed ? "removed" : undefined}>
      <td>{label}</td>
      <td className="share">{`${offer.share}%`}</td>
      <td className="actions">
        {removed ? (
          <button
            type="button"
            disabled={busy}
            onClick={() => run(() => restoreOffer(streamId, offer.id))}
          >
            Bring back
          </button>
        ) : (
          <>
            <button
              type="button"
              className="pin"
              aria-pressed={offer.pinned}
              title={offer.pinned ? "Unpin share" : "Pin share"}
              disabled={busy}
              onClick={() => run(() => pinOffer(streamId, offer.id, !offer.pinned))}
            >
              <PinIcon />
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => run(() => removeOffer(streamId, offer.id))}
            >
              Remove
            </button>
          </>
        )}
      </td>
    </tr>
  );
}

function PinIcon() {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false">
      <path
        d="M10.5 1.5 14.5 5.5 13 6 10.5 8.5 11 12 9.5 13.5 6.75 10.75 3 14.5 2 14.5 2 13.5 5.75 9.75 3 7 4.5 5.5 8 6 10.5 3.5Z"
        fill="currentColor"
      />
    </svg>
  );
}
