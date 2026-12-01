import { type FormEvent, useState } from "react";
import { Link } from "react-router";
import { ApiError, type CreatedCampaign, createCampaign, errorMessage } from "../api";
import { OfferSearch } from "../components/OfferSearch";

const FIELDS = ["name", "geo", "offer_id"] as const;
type Field = (typeof FIELDS)[number];
type FieldErrors = Partial<Record<Field, string>>;

/** Splits an API error into messages for the fields its 422 `loc` names and a general message. */
function splitErrors(error: unknown): { fields: FieldErrors; general: string | null } {
  if (!(error instanceof ApiError) || error.issues.length === 0) {
    return { fields: {}, general: errorMessage(error) };
  }
  const fields: FieldErrors = {};
  const general: string[] = [];
  for (const issue of error.issues) {
    const field = FIELDS.find((name) => issue.loc.includes(name));
    if (field === undefined) {
      general.push(issue.msg);
    } else {
      fields[field] = fields[field] ? `${fields[field]}; ${issue.msg}` : issue.msg;
    }
  }
  return { fields, general: general.length > 0 ? general.join("; ") : null };
}

export function CreateCampaign() {
  const [name, setName] = useState("");
  const [geo, setGeo] = useState("");
  const [offerId, setOfferId] = useState<number | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [created, setCreated] = useState<CreatedCampaign | null>(null);
  // Remounts OfferSearch (which keeps its own text) to clear it after a create.
  const [formKey, setFormKey] = useState(0);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setCreated(null);
    setFormError(null);
    if (offerId === null) {
      setFieldErrors({ offer_id: "Select an offer." });
      return;
    }
    setFieldErrors({});
    setSubmitting(true);
    try {
      setCreated(await createCampaign({ name, geo, offer_id: offerId }));
      // A cleared form keeps a second click on Create from making a duplicate campaign.
      setName("");
      setGeo("");
      setOfferId(null);
      setFormKey((key) => key + 1);
    } catch (error) {
      const { fields, general } = splitErrors(error);
      setFieldErrors(fields);
      setFormError(general);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="page">
      <h1>New campaign</h1>
      <form className="card form" onSubmit={handleSubmit} noValidate>
        <div className="field">
          <label htmlFor="campaign-name">Name</label>
          <input
            id="campaign-name"
            type="text"
            value={name}
            onChange={(event) => setName(event.target.value)}
            aria-invalid={fieldErrors.name ? true : undefined}
            aria-describedby={fieldErrors.name ? "campaign-name-error" : undefined}
          />
          {fieldErrors.name && (
            <p className="field-error" id="campaign-name-error">
              {fieldErrors.name}
            </p>
          )}
        </div>
        <div className="field">
          <label htmlFor="campaign-geo">Geo</label>
          <input
            id="campaign-geo"
            type="text"
            placeholder="MX,AU,RO,..."
            value={geo}
            onChange={(event) => setGeo(event.target.value)}
            aria-invalid={fieldErrors.geo ? true : undefined}
            aria-describedby={fieldErrors.geo ? "campaign-geo-error" : undefined}
          />
          {fieldErrors.geo && (
            <p className="field-error" id="campaign-geo-error">
              {fieldErrors.geo}
            </p>
          )}
        </div>
        <div className="field">
          <label htmlFor="campaign-offer">Offer</label>
          <OfferSearch
            key={formKey}
            id="campaign-offer"
            onChange={setOfferId}
            invalid={fieldErrors.offer_id !== undefined}
            describedBy={fieldErrors.offer_id ? "campaign-offer-error" : undefined}
          />
          {fieldErrors.offer_id && (
            <p className="field-error" id="campaign-offer-error">
              {fieldErrors.offer_id}
            </p>
          )}
        </div>
        {formError && (
          <div className="alert" role="alert">
            {formError}
          </div>
        )}
        <div className="form-actions">
          <button type="submit" className="primary" disabled={submitting}>
            Create
          </button>
        </div>
      </form>
      {created && (
        <section className="card success" aria-labelledby="created-title">
          <h2 id="created-title">Campaign created</h2>
          <dl className="facts">
            <dt>ID</dt>
            <dd>{created.id}</dd>
            <dt>Name</dt>
            <dd>{created.name}</dd>
            <dt>Alias</dt>
            <dd>{created.alias}</dd>
            <dt>URL</dt>
            <dd>
              {created.url ? (
                <a href={created.url} target="_blank" rel="noreferrer">
                  {created.url}
                </a>
              ) : (
                "—"
              )}
            </dd>
          </dl>
          <Link className="button" to={`/campaigns/${created.id}`}>
            Open in editor
          </Link>
        </section>
      )}
    </section>
  );
}
