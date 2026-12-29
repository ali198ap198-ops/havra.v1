import { BadgePercent, X } from "lucide-react";
import { useApiQuery } from "../api/query";
import { campaignEffect } from "../office/billingLogic";
import { campaignText, campaignsFor, formatMoney } from "../shared/jobLogic";
import type { Campaign, InvoiceBasis, Job } from "../shared/jobTypes";

type Props = {
  job: Job;
  campaign: Campaign | null;
  basis: InvoiceBasis | null;
  busy: boolean;
  // Null takes the campaign off the order.
  onSet: (campaign: Campaign | null) => void;
};

const localDay = (iso: string) => new Date(iso).toLocaleDateString("sv-SE");

// The office's one press for a campaign. Says whether a discount is on the
// order or only possible, on which rows it is, and what it takes off.
function JobCampaign({ job, campaign, basis, busy, onSet }: Props) {
  const campaigns = useApiQuery<Campaign[]>("/workshop/campaigns").data ?? [];
  if (campaign) {
    const effect = basis ? campaignEffect(basis) : null;
    return (
      <div className="job-campaign active">
        <BadgePercent size={18} aria-hidden="true" />
        <div>
          <p>
            <span className="campaign-state on">Rabatt aktiv</span> <strong>{campaign.name}</strong> {campaignText(campaign)}
          </p>
          {effect && effect.on && (
            <p className="job-note">
              På {effect.on}: ordinarie {formatMoney(effect.gross)}, rabatt {formatMoney(-effect.off)}, efter rabatt{" "}
              <strong>{formatMoney(effect.net)}</strong> exkl. moms.
            </p>
          )}
          {effect?.kept && <p className="job-note">{effect.kept}</p>}
        </div>
        <button type="button" className="icon-button" aria-label={`Ta bort ${campaign.name}`} disabled={busy} onClick={() => onSet(null)}>
          <X size={16} />
        </button>
      </div>
    );
  }
  const possible = campaignsFor(campaigns, localDay(job.created_at));
  if (possible.length === 0) return null;
  return (
    <div className="job-campaign">
      <BadgePercent size={18} aria-hidden="true" />
      <div>
        <p>
          <span className="campaign-state">Ingen kampanj på ordern</span>
        </p>
        <div className="job-row wrap">
          {possible.map((each) => (
            <button key={each.id} type="button" className="button secondary" disabled={busy} onClick={() => onSet(each)}>
              Lägg på {each.name}, {campaignText(each)}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

export default JobCampaign;
