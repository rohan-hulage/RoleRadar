import { useState } from "react";
import { useNavigate, useParams } from "react-router";
import type { Evidence, JobView } from "../api";
import { useApi } from "../hooks";
import { Bar, Empty, ErrorNote, Loading, Notice, Page, Section, showDate, SourceLink, words } from "../ui";
import { Facts, FormQuestions, JobActions } from "./Jobs";

export function JobDetails() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data, error, reload } = useApi<JobView>(`/jobs/${id}`);
  if (!data) return <Page title="Job details">{error ? <ErrorNote>{error}</ErrorNote> : <Loading />}</Page>;
  return (
    <Page title={data.match.title} actions={!data.application && !data.closed && <JobActions job={data.match} onChange={() => navigate("/")} />}>
      <Contents job={data} onChange={reload} />
    </Page>
  );
}

function Contents({ job, onChange }: { job: JobView; onChange: () => void }) {
  const [resume, setResume] = useState(job.recommendation.resume_name);
  const card = job.scores.find((item) => item.resume_name === resume)!;
  const evidence = job.evidence.find((item) => item.resume_name === resume)!;
  const matched = evidence.matches.filter((item) => item.evidence.length > 0);
  const missing = evidence.matches.filter((item) => item.evidence.length === 0);
  const { pay } = job.match;

  return (
    <>
      <p className="-mt-4 text-muted wrap-anywhere">
        {job.match.company} · <SourceLink source={job.match.source} url={job.match.url} />
      </p>
      {job.match.source === "Remote OK" && (
        <Notice>Read the original before applying. It may ask you to mention a certain word.</Notice>
      )}
      {job.warnings.length > 0 && (
        <Notice>
          <p className="font-semibold">Checks on this job</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {job.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </Notice>
      )}

      {job.application?.applied_on && (
        <Notice>
          You applied on {showDate(job.application.applied_on)}. Status: {words(job.application.state)}.
        </Notice>
      )}
      {job.closed && <Notice>This job no longer takes applications, so it is not on your list.</Notice>}
      {!job.application && !job.closed && job.match.why_yours && (
        <Notice>
          <p>{job.match.why_yours}</p>
          {job.match.form && (
            <div className="mt-2">
              <FormQuestions job={job.match} onSaved={onChange} />
            </div>
          )}
        </Notice>
      )}
      <Section title="At a glance">
        <Facts job={job.match} yourYears={job.your_years} />
        {pay?.amount && (
          <div className="mt-4 border-t border-line pt-4 text-sm">
            <p>
              Salary estimate, looked up {showDate(pay.looked_on)}: {pay.about}
            </p>
            <ul className="mt-2 space-y-1">
              {pay.quotes.map((quote) => (
                <li key={quote.url + quote.text} className="wrap-anywhere">
                  “{quote.text}”{" "}
                  <a href={quote.url} target="_blank" rel="noopener" className="text-accent underline underline-offset-2">
                    {quote.title}
                  </a>
                </li>
              ))}
            </ul>
          </div>
        )}
      </Section>
      {job.match.partial && (
        <Notice>{job.match.source} gave only a short extract, not the full description. Open the posting to read it. The score is only a guess.</Notice>
      )}

      <Section title="Recommended resume">
        <p>
          <strong className="font-semibold">{job.recommendation.resume_name}</strong>. {job.recommendation.reason}
        </p>
        {job.scores.length > 1 && (
          <label className="mt-4 flex flex-wrap items-center gap-2 text-sm">
            Show results for
            <select value={resume} onChange={(e) => setResume(e.target.value)} className="field w-auto">
              {job.scores.map((item) => (
                <option key={item.resume_name} value={item.resume_name}>
                  {item.resume_name} ({item.score})
                </option>
              ))}
            </select>
          </label>
        )}
      </Section>

      <Section title="Score">
        <p className="mb-5 flex flex-wrap items-baseline gap-x-3">
          <span className="text-5xl font-semibold">{card.score}</span>
          <span className="text-muted">
            out of 100, {card.verdict}. {Math.round(card.coverage * 100)}% of it rests on stated facts.
          </span>
        </p>
        <ul className="space-y-4">
          {card.parts.map((part) => (
            <li key={part.name} className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
              <span className="font-medium first-letter:uppercase">{words(part.name)}</span>
              <div>
                {part.status !== "not_applicable" && (
                  <div className="mb-1 grid grid-cols-[1fr_5rem] items-center gap-3">
                    <Bar value={part.points} max={part.max_points} track />
                    <span className="text-right tabular-nums">
                      {part.points} / {part.max_points}
                    </span>
                  </div>
                )}
                <p className="text-muted wrap-anywhere">
                  {part.status === "unknown" && "Not stated, so it earns half. "}
                  {part.status === "not_applicable" && "Not counted. "}
                  {part.note}
                </p>
              </div>
            </li>
          ))}
        </ul>
      </Section>

      <div className="grid items-start gap-6 lg:grid-cols-[3fr_2fr]">
        <Section title="Evidence" note="Exact lines from your resume.">
          <ul className="space-y-4">
            {matched.map(({ requirement, evidence: quotes }) => (
              <li key={requirement.any_of.join()}>
                <p className="font-medium">
                  {requirement.any_of.join(" or ")}
                  <Kind mustHave={requirement.must_have} />
                </p>
                <Quotes items={quotes} />
              </li>
            ))}
            {evidence.years.years !== null && (
              <li>
                <p className="font-medium">{evidence.years.years} years of dated work</p>
                <Quotes items={evidence.years.evidence} />
              </li>
            )}
          </ul>
          {!matched.length && evidence.years.years === null && <Empty>None found.</Empty>}
        </Section>

        <Section title="Gaps" note="This resume does not show these.">
          <ul className="space-y-2">
            {missing.map(({ requirement }) => (
              <li key={requirement.any_of.join()}>
                {requirement.any_of.join(" or ")}
                <Kind mustHave={requirement.must_have} />
              </li>
            ))}
          </ul>
          {!missing.length && (
            <Empty>{evidence.matches.length ? "None." : "The job lists no requirements to check."}</Empty>
          )}
        </Section>
      </div>

    </>
  );
}

const Kind = ({ mustHave }: { mustHave: boolean }) => (
  <span className="ml-2 text-sm font-normal text-muted">{mustHave ? "must-have" : "nice-to-have"}</span>
);

function Quotes({ items }: { items: Evidence[] }) {
  return items.map((item) => (
    <blockquote key={item.line_no} className="mt-1 text-sm wrap-anywhere">
      <span className="text-muted">Line {item.line_no}: </span>“{item.quote}”
    </blockquote>
  ));
}
