# Mira development trial

This optional local console example uses the existing scheduler. Check
`jobs` first and reuse an existing responsibility. Only add the Job once.

```text
job add "Tend to my development" --target agent:mira --description "Own my development roadmap and improvement backlog. Use recent evidence to prioritize one useful improvement or unresolved question at a time. Consider my capabilities, authority, embodiment, recurring work, costs and resource limits. Maintain compact, evidence-linked working notes in this Job workspace when useful. Preserve decisions, consolidate duplicates and retire stale items. Report what changed, what remains blocked and when to revisit it. Assess whether this review cadence earns its cost. A quiet review is valid. Recommend changes requiring approval. Do not modify other Jobs, change configuration or schedules, initiate work, contact anyone or perform physical actions."
```

Substitute the returned Job ID for JOB22. Check `job schedules JOB22`
first to avoid duplicate rules. These dates cover eight opportunities
starting December 22, 2026. Choose future expiries for a later trial.

```text
job schedule add JOB22 weekly tuesday 10:15 --timezone America/Toronto --expires 2027-02-01
job schedule add JOB22 weekly thursday 10:15 --timezone America/Toronto --expires 2027-01-03
job schedules JOB22
```

The second rule expires after two Thursdays. The last Tuesday is January 26.
Offline days can be missed. After the first review check `job latest-result JOB22`,
`job files JOB22` and `cost job JOB22`. Look for one consequential question
resolved or narrowed and evidence of which work is still waiting. No document
rewrite is required on a quiet review. At the end compare changed decisions
against expenditure and operator interventions before renewing. To end early,
disable the trial schedule IDs shown by the console. Schedule expiry leaves
the Job definition and records intact.
