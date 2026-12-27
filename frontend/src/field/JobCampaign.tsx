import { BadgePercent, X } from "lucide-react";
import { useApiQuery } from "../api/query";
import { campaignText, campaignsFor } from "../shared/jobLogic";
import type { Campaign, Job } from "../shared/jobTypes";

type Props = {
  job: Job;
  campaign: Campaign | null;
  busy: boolean;
  // Null takes the campaign off the order.
  onSet: (campaign: Campaign | null) => void;
};

const localDay = (iso: string) => new Date(iso).toLocaleDateString("sv-SE");

// The office's one press for a campaign: the ones running when the order
// was booked, and the one the order has.
function JobCampaign({ job, campaign, busy, onSet }: Props) {
  const campaigns = useApiQuery<Campaign[]>("/workshop/campaigns").data ?? [];
  if (campaign) {
    return (
      <p className="job-campaign">
        <BadgePercent size={18} aria-hidden="true" />
        <span>
          <strong>{campaign.name}</strong> {campaignText(campaign)}
        </span>
        <button type="button" className="icon-button" aria-label={`Ta bort ${campaign.name}`} disabled={busy} onClick={() => onSet(null)}>
          <X size={16} />
        </button>
      </p>
    );
  }
  const possible = campaignsFor(campaigns, localDay(job.created_at));
  if (possible.length === 0) return null;
  return (
    <div className="job-row wrap">
      {possible.map((each) => (
        <button key={each.id} type="button" className="button secondary" disabled={busy} title={campaignText(each)} onClick={() => onSet(each)}>
          <BadgePercent size={18} aria-hidden="true" /> {each.name} {Number(each.percent).toLocaleString("sv-SE")} %
        </button>
      ))}
    </div>
  );
}

export default JobCampaign;
