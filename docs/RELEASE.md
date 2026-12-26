# Release evidence

Record date, reviewer, tested SHA and sanitized evidence for every item. Pending boxes are not evidence.

- [ ] Official unlock source and UTC timestamp precede public repository creation UTC.
- [ ] Signed-out GitHub access works. Protected main and merged PRs verified.
- [ ] Full-history and directory scans clean. No secret-bearing artifacts or shared passwords.
- [ ] Fresh clone follows README with .env.example and supplied data.
- [ ] CI and local regression checks passed. Data counts and migrations verified.
- [ ] Live HTTPS root in incognito, guest, personas, signup, logout and mobile checked.
- [ ] Public smoke script passed. Exact eval route and MCP path work with no redirects.
- [ ] Inspector verified eight names, typed input/output schemas, unsafe rejection, approval and tracking.
- [ ] Real Groq and MCP evaluation covered at least 25 intents. Actual costs or missing usage disclosed.
- [ ] README, AI log, architecture, trade-offs and limitations match deployed version.
- [ ] Walkthrough includes an actual failure, change and retest. Public URLs rechecked after final deploy.
