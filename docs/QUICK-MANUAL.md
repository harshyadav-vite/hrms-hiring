# HRMS Hiring Module: Quick Manual

This manual is for the people who use the hiring module day to day. It shows who can do what, how a hire moves from a request to a joined person, and the steps for common tasks.

**Version:** v1.7.0, 28-12-2026. Dates are shown as DD-MM-YYYY. Money is in ₹.

## Contents

1. [Roles at a glance](#1-roles-at-a-glance)
2. [Who can do what](#2-who-can-do-what)
3. [Flowcharts](#3-flowcharts)
4. [How-to by role](#4-how-to-by-role)
5. [What candidates see](#5-what-candidates-see)
6. [Ready-made templates](#6-ready-made-templates)
7. [Glossary](#7-glossary)
8. [Who do I ask?](#8-who-do-i-ask)
9. [Notes for the maintainer](#9-notes-for-the-maintainer)

---

## 1. Roles at a glance

### Two kinds of scope

**Company membership.** Your roles belong to a company. One person can belong to several companies, with different roles in each. Use the company switcher at the top to change company. You never see one company's data while working in another.

**Job scope.** Some people see only certain jobs.

- HR admins and recruiters see every job in the company.
- Hiring managers see jobs in their departments, and jobs where they are named as hiring manager.
- Panel members see only the jobs whose panel they sit on. There they see only candidates who have an interview that is not cancelled.

One person can hold more than one role. Their privileges then add up.

### The roles

| Role | Meant for | Main responsibilities | Can | Cannot |
|---|---|---|---|---|
| **HR admin** | Person who owns hiring for the company | Approve requisitions and job posts, publish jobs, keep templates and lists, restore rejected people, manage the blacklist | See every job and applicant, see candidate contact details and salary, approve, publish, move, reject, verify documents | Approve their own requisition or their own job post, release an offer letter, record a panel decision (unless on the panel), create users or change company or mail settings |
| **Recruiter** | Person who runs the pipeline | Build job posts and forms, screen and shortlist, schedule interviews, mark attendance | See every job and applicant, move and reject, schedule, export | Raise or approve requisitions, approve or publish jobs, enter test marks, request or verify documents, release offers, see full contact details or salary |
| **Hiring manager** | Head of the team that is hiring | Raise requisitions, build job posts with test, checklist and offer template, mark test scores, check documents, release offer letters | Work on their own jobs only: raise, submit, score, request and verify documents, release offers | Approve requisitions or job posts, publish, move or reject applicants, schedule interviews, see salary or full contact details |
| **Panel member (company role)** | Staff who mostly interview | See their interviews | Open the Interviews and Masters screens (view only) | Anything else without a panel seat |
| **Panel seat** (per job, not a company role) | Anyone chosen for a job's interview panel | Interview, record the decision and score, pass on the agreed salary | Open the interview packet, resume, test set and documents of that job's interview candidates, add notes, print | See other candidates, move or reject, mark attendance, enter test marks, read salary |
| **Technical admin** (a setting on the user, not a company role) | System owner, usually IT | Companies, users and roles, mail settings, system health, logs | Every privilege, in every company | Record a panel decision or forward salary without a seat on that job's panel |

Notes on the technical admin:

- They may approve their own requisition or job post. This is recorded in the Activity log as an override.
- They are not sent the "waiting for your approval" notice for requisitions.
- The last active technical admin cannot be removed.

---

## 2. Who can do what

Key: ✓ yes, ✗ no, **Own** = only for their own jobs or departments, **Seat** = only with a panel seat on that job.

"Panel" means a person with a panel seat on the job. The technical admin column is ✓ unless it says otherwise.

### Requisitions and jobs

| Action | HR admin | Recruiter | Hiring mgr | Panel | Tech admin |
|---|---|---|---|---|---|
| View requisitions | ✓ | ✓ | Own | ✗ | ✓ |
| Raise a requisition | ✓ | ✗ | ✓ | ✗ | ✓ |
| Edit or submit a requisition | Raised by them | ✗ | Raised by them | ✗ | ✓ |
| Approve or return a requisition | ✓ not their own | ✗ | ✗ | ✗ | ✓ |
| Close an approved requisition | ✓ | ✗ | ✗ | ✗ | ✓ |
| Create, edit, clone a job post | ✓ | ✓ | Own | ✗ | ✓ |
| Submit a job post for review | ✓ | ✓ | Own | ✗ | ✓ |
| Approve or send back a job post | ✓ not their own | ✗ | ✗ | ✗ | ✓ |
| Publish, pause, resume, close, reopen, archive | ✓ | ✗ | ✗ | ✗ | ✓ |
| Build the application form and form templates | ✓ | ✓ | Own | ✗ | ✓ |
| Set the panel and score scale | ✓ | ✓ | Own | ✗ | ✓ |
| Create the test set | ✓ | ✗ | Own | ✗ | ✓ |
| Build the document checklist | ✓ | ✗ | Own | ✗ | ✓ |
| Choose the job's offer letter template | ✓ | ✗ | Own | ✗ | ✓ |
| Choose the job's pipeline (stage template) | ✓ | ✓ | Own | ✗ | ✓ |

### Applicants, interviews, documents, offers

| Action | HR admin | Recruiter | Hiring mgr | Panel | Tech admin |
|---|---|---|---|---|---|
| View applicants | ✓ | ✓ | Own | Seat | ✓ |
| Move between stages | ✓ | ✓ | ✗ | ✗ | ✓ |
| Reject | ✓ | ✓ | ✗ | ✗ | ✓ |
| Restore a rejected person | ✓ | ✗ | ✗ | ✗ | ✓ |
| Notes | ✓ | ✓ | Own | Seat | ✓ |
| Tags | ✓ | ✓ | Own | ✗ | ✓ |
| Export applicant list | ✓ | ✓ | Own | ✗ | ✓ |
| Schedule, reschedule, cancel interviews | ✓ | ✓ | ✗ | ✗ | ✓ |
| Mark Present or Absent | ✓ | ✓ | Own | ✗ | ✓ |
| Enter written test marks | ✓ | ✗ | Own | ✗ | ✓ |
| View the test answer key | ✓ | ✗ | Own | ✗ | ✓ |
| Open the interview packet | ✓ | ✓ | Own | Seat | ✓ |
| Record the panel decision and score | ✗ | ✗ | ✗ | Seat | Seat |
| View requested documents | ✓ | ✓ | Own | Seat | ✓ |
| Request documents | ✓ | ✗ | Own | ✗ | ✓ |
| Verify or send back documents | ✓ | ✗ | Own | ✗ | ✓ |
| Cancel a document request | ✓ | ✗ | ✗ | ✗ | ✓ |
| Release, revise, withdraw an offer letter | ✗ | ✗ | Own | ✗ | ✓ |
| View offer letters | ✓ | ✓ | Own | ✗ | ✓ |

### Salary and private data

| Information | HR admin | Recruiter | Hiring mgr | Panel | Tech admin |
|---|---|---|---|---|---|
| Requisition budget range | ✓ | ✓ | Own | ✗ | ✓ |
| Candidate's full email and phone (others see them masked) | ✓ | ✗ | ✗ | ✗ | ✓ |
| Candidate's salary answers (needs a typed reason) | ✓ | ✗ | ✗ | ✗ | ✓ |
| Forward the salary agreed in the interview | ✗ | ✗ | ✗ | Seat | Seat |
| Read the agreed salary | ✓ | ✗ | ✗ | ✗ | ✓ |
| Hiring record (includes the agreed salary) | ✓ | ✗ | ✗ | ✗ | ✓ |
| Uploaded documents (Aadhaar, PAN, bank proof, marksheets) | ✓ | ✓ | Own | Seat | ✓ |

- Every time the agreed salary or a hiring record is read, it is logged.
- Whoever forwards a salary cannot read it back. They only see that it was sent, when and by whom.
- Offer letters never contain salary. A template that mentions salary is refused.
- Documents hold private data. Open them only when your task needs it.

### Settings and administration

| Action | HR admin | Recruiter | Hiring mgr | Panel member role | Tech admin |
|---|---|---|---|---|---|
| Pipeline stages and stage templates | ✓ | ✗ | ✗ | ✗ | ✓ |
| Offer letter templates (add, edit) | ✓ | ✗ | ✓ | ✗ | ✓ |
| Offer letter templates (view) | ✓ | ✓ | ✓ | ✗ | ✓ |
| Masters (view) | ✓ | ✓ | ✓ | ✓ | ✓ |
| Masters (add, edit) | ✓ | ✗ | ✗ | ✗ | ✓ |
| Rehire defaults | ✓ | ✗ | ✗ | ✗ | ✓ |
| Blacklist | ✓ | ✗ | ✗ | ✗ | ✓ |
| Applicant tags (rename, merge) | ✓ | ✗ | ✗ | ✗ | ✓ |
| Email templates | ✓ | ✗ | ✗ | ✗ | ✓ |
| Sent messages (read, export, resend) | ✓ | ✗ | ✗ | ✗ | ✓ |
| See which emails a candidate was sent | ✓ | ✓ | ✓ | ✗ | ✓ |
| Company settings, Mail server, Senders, WhatsApp | ✗ | ✗ | ✗ | ✗ | ✓ |
| Companies, Users and roles | ✗ | ✗ | ✗ | ✗ | ✓ |
| Activity log, Background jobs, System health | ✗ | ✗ | ✗ | ✗ | ✓ |
| Backups (status on System health) | ✗ | ✗ | ✗ | ✗ | ✓ |

WhatsApp settings are present but sending is switched off.

---

## 3. Flowcharts

### 3.1 Requisition (the request to hire)

```mermaid
stateDiagram-v2
    [*] --> Draft : Hiring manager or HR admin raises it
    Draft --> Submitted : Raiser sends for approval
    Submitted --> Approved : HR admin approves
    Submitted --> Returned : HR admin returns with a comment
    Returned --> Submitted : Raiser corrects and sends again
    Approved --> Closed : HR admin closes it
    Closed --> [*]
```

- Only the person who raised it can edit or submit it.
- The requisition number is given at the first submit.
- Budget range and target joining date are needed before you can submit.
- The person who raised it cannot approve or return it. If your only HR admin raises one, another HR admin or the technical admin must decide it.
- An approved requisition is locked. For more openings, raise a new one.
- HR admins are notified when one is waiting. The raiser is notified of the decision.

### 3.2 Job post

```mermaid
stateDiagram-v2
    state "In review" as InReview
    [*] --> Draft : Created from an approved requisition
    Draft --> InReview : Author submits for review
    InReview --> Approved : HR admin approves
    InReview --> Draft : HR admin sends back with a comment
    Approved --> Published : HR admin publishes
    Published --> Paused : HR admin pauses
    Paused --> Published : HR admin resumes
    Published --> Closed : HR admin or closing date
    Paused --> Closed : HR admin or closing date
    Closed --> Published : HR admin reopens with a new date
    Draft --> Archived : HR admin archives
    Closed --> Archived : HR admin archives
    Approved --> InReview : Edited
    Published --> InReview : Edited
    Paused --> InReview : Edited
```

- Only **Published** jobs accept applications.
- Before review a post needs: a requisition, a description, at least two panel members, maximum test marks, a document checklist and an offer letter template. Rehire jobs may skip the test.
- The author cannot approve their own post.
- Changing the title, description, salary or form of an approved, published or paused post sends it back to review. It stops taking applications until approved and published again. Panel, test set, checklist and settings changes do not do this.
- A job closes by itself at 23:59 IST on its closing date.
- Publishing also needs the company setup to be complete.

### 3.3 The whole hiring journey

```mermaid
flowchart TD
    subgraph HM["Hiring manager"]
        R1["Raise requisition"]
        J1["Build job post: form, test, checklist, offer template"]
        D1["Request and verify documents"]
        O1["Release offer letter"]
    end
    subgraph AP["Approver (HR admin)"]
        A1{"Approve requisition?"}
        A2{"Approve job post?"}
        P1["Publish job"]
    end
    subgraph HR["HR admin / Recruiter"]
        S1["Screen and shortlist"]
        S2["Schedule interview"]
        S3["Mark attendance"]
    end
    subgraph CA["Candidate"]
        C1["Apply with email code"]
        C2["Confirm interview and attend"]
        C3["Upload documents"]
        C4{"Accept offer?"}
    end
    subgraph PA["Panel"]
        I1["Interview, record decision and score"]
    end

    R1 --> A1
    A1 -- Returned --> R1
    A1 -- Yes --> J1
    J1 --> A2
    A2 -- Sent back --> J1
    A2 -- Yes --> P1
    P1 --> C1
    C1 --> S1
    S1 --> S2
    S2 --> C2
    C2 --> S3
    S3 --> I1
    I1 -- Qualified --> D1
    D1 --> C3
    C3 --> D1
    D1 -- All verified --> O1
    O1 --> C4
    C4 -- Yes --> H["Hired"]
    C4 -- No --> X["Offer declined"]
    H -. "Workman pipeline only" .-> W["Workman onboarding (under development)"]
```

- A recruiter or HR admin can also build the job post. The test set, checklist and offer template must be done by an HR admin or the hiring manager.
- The written test marks are entered by the hiring manager or HR admin.
- An HR admin can also request and verify documents. Only the hiring manager (or technical admin) releases the offer.
- **Workman onboarding** appears only on jobs that use the "Workman onboarding pipeline". It is under development: the board shows it, but nobody can be moved into it. Jobs on the "Standard pipeline" end at Hired.

### 3.4 Application stages

```mermaid
flowchart LR
    AP[Applied] --> SC[Screening]
    SC --> SL[Shortlisted]
    SL --> CS["Custom stages"]
    CS --> IV[Interview]
    SL --> IV
    IV -- "Request documents" --> DO[Documents]
    DO -- "Cancel request" --> IV
    DO -- "Release offer" --> OF[Offer]
    OF -- "Withdraw offer" --> DO
    OF -- "Candidate accepts" --> HI[Hired]
    OF -- "Candidate declines" --> OD[Offer declined]
    AP -. "any open stage" .-> RJ[Rejected]
    AP -. "any open stage" .-> WD[Withdrawn]
    RJ -. "HR admin restores to the earlier stage" .-> AP
```

- Before Interview, a recruiter or HR admin can move people among Applied, Screening, Shortlisted and custom stages, forwards or back.
- **Interview** starts only when an interview is scheduled, from Shortlisted or a custom stage.
- **Documents** needs a Qualified decision with a score in the last interview round.
- **Offer** needs all required documents verified.
- **Rejected** needs a reason. A restored person returns to the stage they were in.
- **Withdrawn** is the candidate's own choice. Withdrawn, Offer declined and Hired are final.

---

## 4. How-to by role

The menu groups are **Main**, **Hiring**, **Interviews**, **Hiring setup**, **Company and messages** and **Administration**. You see only the items you are allowed to open. **Home** (under Main) shows today's work and items that need attention.

### Technical admin: set up a company and its users

1. Open **Administration > Companies** and add the company with **New company**.
2. In the company, open **Company and messages > Company settings** and fill in the details and branding.
3. Set up **Mail server** and **Senders**, and send a test.
4. Open **Administration > Users** and choose **New user**, or **Import** for many.
5. Give each user their companies and roles. Give hiring managers their departments.
6. Check **System health** and **Background jobs** regularly. Read the **Activity log** when you need to know who did what.

Staff accounts with no sign-in for 90 days are switched off. The technical admin can reactivate them.

### HR admin: prepare for hiring

1. Open **Hiring setup > Masters** and check departments, locations, employment types and rejection reasons.
2. Open **Hiring setup > Pipeline stages** to add custom stages and stage templates.
3. Open **Hiring setup > Offer letter templates** and check the letter is ready.
4. Open **Company and messages > Email templates** and check the wording.
5. Set **Rehire defaults** and **Blacklist** if you use them.
6. Ask the technical admin to add or change users.

### Hiring manager or HR admin: raise a requisition

1. Open **Hiring > Requisitions** and choose **New requisition**.
2. Enter department, role title, openings and reason (New role, Replacement or Rehire).
3. For Replacement, give the reason, grade and whom it replaces. For Rehire, give the reason and the former employee's name and ID.
4. Enter the budget range in ₹ per year and the target joining date.
5. Save, then choose **Send for approval**.
6. If it comes back, read the comment, edit it and send it again.

You can also bring in many requisitions with **Import**.

### Approver (HR admin): approve or return a requisition

1. Open **Home** and choose "Requisitions waiting for approval", or open **Hiring > Requisitions**.
2. Open the requisition and check role, openings, budget and reason.
3. Choose **Approve**, or **Return** and write what must change.
4. Close it with **Close requisition** when no more people will be hired against it.

### HR admin, Recruiter or Hiring manager: create and publish a job

1. Open **Hiring > Jobs** and choose **New job**. Pick an approved requisition.
2. On **Job details**, write the description and set the closing date.
3. On **Application form**, choose **Start from template** or add questions, then publish the form version.
4. On **Test set** (HR admin or hiring manager), set maximum marks and add papers.
5. On **Panel and scoring**, choose at least two people, the score scale and the rounds.
6. On **Documents** (HR admin or hiring manager), build the checklist.
7. On **Offer and settings**, choose the offer letter template (HR admin or hiring manager) and the pipeline.
8. Choose **Submit for review**. An HR admin who did not write it chooses **Approve**, then **Publish**.

### Recruiter or HR admin: screen, shortlist and schedule

1. Open **Hiring > Applicants**, or the job's applicants. Use the list or the **Board** view.
2. Open a person to read the overview, resume and answers.
3. Use **Add tag** and notes to share your view.
4. Use **Move** to Screening, then Shortlisted or a custom stage. You can select many at once.
5. Use **Reject** with a reason. Tick the email option only if you want the person told.
6. Choose **Schedule interview** for shortlisted people.
7. Watch **Interviews** for people who cannot attend, shown in red. Reschedule or cancel.

### Recruiter, HR admin or Hiring manager: interview day

1. Open **Interviews > Interviews**.
2. Choose **Open day sheet** for the interview day.
3. Mark each person **Present** or **Absent**.
4. Hiring manager or HR admin: enter the written test marks, or tick **Did not take the test** and give a reason.

An Absent person stays in Interview. The recruiter decides what to do next.

### Panel member: interview and decide

1. Open **Interviews > Interviews**. If you see the **My panels** switch, choose it.
2. Choose **Open packet** for the candidate.
3. Read the resume, answers and test result.
4. Check that attendance is marked. If not, ask the recruiter or hiring manager. You cannot mark it.
5. Tick the panel members present, including yourself.
6. Choose **Qualified**, **Not qualified** or **On hold**, enter the score and save. An absent candidate can only be put On hold.
7. To change a decision, give a reason. It is locked once documents are requested.
8. After a Qualified decision, you may forward the agreed salary to the HR admin.

### Hiring manager or HR admin: documents

1. Open the candidate and choose **Request documents**.
2. Check the list and due date (7 days unless you change it), then send.
3. When files arrive, open the **Documents** tab.
4. **Verify** each item, or choose **Ask for re-upload** and say what to fix. Then choose **Send back** so the candidate is told.
5. When everything required is verified, the offer can be released.
6. Only an HR admin can cancel a request. This also unlocks the panel decision.

### Hiring manager: release the offer letter

1. Open the candidate and go to the **Offer** tab, or choose **Release offer letter**.
2. Enter designation, joining date and the other fields.
3. Preview the letter and check it.
4. Choose **Release letter**. The candidate gets it by email.
5. If something is wrong before they answer, **Revise** or **Withdraw** it.
6. When they accept, they move to Hired. The HR admin can then open the **Hiring record**.

---

## 5. What candidates see

Candidates do not need an account.

1. They find the job on the careers page, or through its link or QR code.
2. They enter their email and receive a 6-digit code, valid for 10 minutes.
3. They fill in the form, upload a resume, accept the declaration and submit.
4. They receive an email with a link to their status page. A trusted browser is remembered for 30 days.
5. There they can **Confirm** an interview or say they cannot attend, with a reason.
6. They upload requested documents, then **Accept offer** (tick "I accept" and type their full name) or **Decline offer**.
7. They can withdraw their application.

| Our stage | What the candidate sees |
|---|---|
| Applied | Received |
| Screening, Shortlisted, custom stages | Under review (a custom stage may have its own wording) |
| Interview | Interview |
| Documents | Documents requested |
| Offer | Offer letter |
| Hired | Hired |
| Rejected | Not selected |
| Withdrawn | Withdrawn |
| Offer declined | Offer declined |

Candidates never see internal notes, scores, panel members or your salary records.

---

## 6. Ready-made templates

Templates belong to one company. You choose them for each job.

| Template | Where you choose it |
|---|---|
| Application form templates | Job builder > **Application form** > **Start from template** |
| Document checklists (names beginning "Standard –") | Job builder > **Documents** > **Start from template** |
| Pipeline: **Standard pipeline** (ends at Hired) | Job builder > **Offer and settings** > Pipeline stages > **Stage template** |
| Pipeline: **Workman onboarding pipeline** (adds the step under development) | Same place |
| Pipeline: **Demo pipeline** (only where demo data is loaded) | Same place |

If a template is missing in your company, ask your HR admin. "Company default" uses the company's usual pipeline.

---

## 7. Glossary

| Word | Meaning |
|---|---|
| Requisition | The internal request to hire, with openings and budget |
| Job post | The advert and its form, built from an approved requisition |
| Application | One candidate's application to one job |
| Stage | Where an application is now |
| Custom stage | An extra step your company adds between Applied and Interview |
| Stage template | A set of stages a job follows (its pipeline) |
| Panel | The people chosen to interview for a job |
| Interview packet | One screen with what the panel needs for a candidate |
| Day sheet | The list of candidates for an interview day |
| Checklist | The documents asked from a candidate |
| Hiring record | A private summary of a completed hire, including the agreed salary |
| Masters | Shared lists such as departments and locations |
| Blacklist | Emails or phone numbers that may not apply |

---

## 8. Who do I ask?

| Question or problem | Ask |
|---|---|
| I cannot sign in, or need an account or a new role | Technical admin |
| Emails are not going out | HR admin checks **Sent messages**, then the technical admin |
| My requisition is waiting or was returned | HR admin |
| My job post will not submit or publish | HR admin |
| I cannot see a job | HR admin (check your department or panel seat) |
| Interview times and attendance | The job's recruiter |
| Test marks, documents, offer letter | Hiring manager, then HR admin |
| A rejected candidate should come back | HR admin |
| Salary questions | HR admin |
| The system is slow or down, or data must be restored | Technical admin |

---

## 9. Notes for the maintainer

- Releasing offers is held by the hiring manager and technical admin only. The HR admin cannot release. This matches the plan and contracts.
- Recruiters and panel members can view uploaded identity and bank documents. Confirm this is intended.
- The test set, checklist and offer template cannot be set by a recruiter, so a recruiter alone cannot finish a job post.
- Closing a requisition has no self-check: an HR admin may close one they raised.
- The pipeline is chosen under "Offer and settings", not on a separate "Pipeline stages" tab.
- The code seeds only the Standard and Workman onboarding pipelines. The application form templates and "Standard –" checklists are company data and were not checked for this manual.
- Screen and button names were read from the source, not checked in a running app.
