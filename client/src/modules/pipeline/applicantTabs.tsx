import type { ApplicantTab } from "@/app/registry-types";
import { asDetail } from "./components/bits";
import { AnswersTab } from "./tabs/AnswersTab";
import { EmailsTab } from "./tabs/EmailsTab";
import { HistoryTab } from "./tabs/HistoryTab";
import { NotesTab } from "./tabs/NotesTab";
import { OtherApplicationsTab } from "./tabs/OtherApplicationsTab";
import { OverviewTab } from "./tabs/OverviewTab";
import { ResumeTab } from "./tabs/ResumeTab";

/**
 * U16's own tabs. Order slots follow CONTRACTS section 11 so other units land between them:
 * overview 10, answers 20, resume 30, interviews 40, assessment 50, decisions 60, documents 70,
 * offer 80, emails 90, notes 100, other applications 105, history 110, salary 120.
 */
export const applicantTabs: ApplicantTab[] = [
  {
    id: "overview",
    label: "Overview",
    order: 10,
    Component: ({ company, application }) => (
      <OverviewTab company={company} application={asDetail(application)} />
    ),
  },
  {
    id: "answers",
    label: "Answers",
    order: 20,
    Component: ({ company, application }) => (
      <AnswersTab company={company} application={asDetail(application)} />
    ),
  },
  {
    id: "resume",
    label: "Resume",
    order: 30,
    Component: ({ company, application }) => (
      <ResumeTab company={company} application={asDetail(application)} />
    ),
  },
  {
    id: "emails",
    label: "Emails",
    order: 90,
    Component: ({ company, application }) => (
      <EmailsTab company={company} application={asDetail(application)} />
    ),
  },
  {
    id: "notes",
    label: "Notes",
    order: 100,
    Component: ({ company, application }) => (
      <NotesTab company={company} application={asDetail(application)} />
    ),
  },
  {
    id: "other-applications",
    label: "Other applications",
    order: 105,
    Component: ({ company, application }) => (
      <OtherApplicationsTab company={company} application={asDetail(application)} />
    ),
  },
  {
    id: "history",
    label: "History",
    order: 110,
    Component: ({ company, application }) => (
      <HistoryTab company={company} application={asDetail(application)} />
    ),
  },
];
