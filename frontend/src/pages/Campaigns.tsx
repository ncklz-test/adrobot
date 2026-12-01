import { useEffect, useState } from "react";
import { Link } from "react-router";
import { type CampaignSummary, errorMessage, listCampaigns } from "../api";

export function Campaigns() {
  const [campaigns, setCampaigns] = useState<CampaignSummary[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState("");

  useEffect(() => {
    let ignore = false;
    listCampaigns().then(
      (list) => {
        if (!ignore) setCampaigns(list);
      },
      (err: unknown) => {
        if (!ignore) setError(errorMessage(err));
      },
    );
    return () => {
      ignore = true;
    };
  }, []);

  const needle = filter.trim().toLowerCase();
  const shown = (campaigns ?? []).filter((campaign) =>
    `${campaign.id} ${campaign.name} ${campaign.alias}`.toLowerCase().includes(needle),
  );

  return (
    <section className="page">
      <h1>Campaigns</h1>
      {error && (
        <div className="alert" role="alert">
          {error}
        </div>
      )}
      {campaigns === null && error === null && <p className="muted">Loading…</p>}
      {campaigns !== null && (
        <>
          <input
            type="search"
            className="filter"
            aria-label="Filter"
            placeholder="Filter by ID, name or alias"
            value={filter}
            onChange={(event) => setFilter(event.target.value)}
          />
          <table className="table">
            <thead>
              <tr>
                <th scope="col">ID</th>
                <th scope="col">Name</th>
                <th scope="col">Alias</th>
              </tr>
            </thead>
            <tbody>
              {shown.map((campaign) => (
                <tr key={campaign.id}>
                  <td>{campaign.id}</td>
                  <td>
                    <Link to={`/campaigns/${campaign.id}`}>{campaign.name}</Link>
                  </td>
                  <td>{campaign.alias}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {shown.length === 0 && (
            <p className="muted">
              {campaigns.length === 0 ? "No campaigns." : "No campaigns match the filter."}
            </p>
          )}
        </>
      )}
    </section>
  );
}
