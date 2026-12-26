# Mieru: product

> What Mieru is for, who uses it, and what "done" means for each feature. How it works is in [architecture/](architecture/README.md); the build order is in [roadmap.md](roadmap.md).

---

## Problem

Small sites (indie products, blogs, documentation, small businesses) want to know three things: **how many people came, where from, and what they looked at**. Google Analytics answers with a script over 100 KB, cookies, a consent banner and a dashboard built for marketing teams. Plausible showed there is a paying market for the opposite: a tiny script, no cookies, one page of numbers.

Mieru is a smaller Plausible, built end to end: a write-heavy pipeline, a columnar store, a dashboard and the operations around them.

**In one line:** "See your traffic, not your visitors." Privacy-first, a 1 KB script, custom properties on every plan.

---

## People

| Persona | Who | Needs | Pain today |
|---|---|---|---|
| **Site owner** (customer) | An indie developer or small business with 1-5 sites | Install in two minutes, trust the numbers, hear when something happens | GA is heavy and needs a banner; Plausible's custom properties cost the top tier |
| **Visitor** (data subject) | Anyone reading a site that uses Mieru | Not to be identified, tracked across sites or slowed down | Tracking scripts and consent pop-ups |
| **Operator** | Runs Mieru | See the pipeline's health, deploy without losing events, keep the bill under 15 EUR a month | When something breaks at 2 a.m., no one else fixes it |

---

## Stories in the MVP

These stories are the functional requirements. Each id is a key in [features.json](features.json), which holds the command that proves it.

### Tracking

| ID | Story | Accepted when |
|---|---|---|
| T1 | As a site owner, I add one script tag and page views appear | Loading a page sends one `POST /api/event` with `n=pageview`, the URL and the referrer; the visit shows in the dashboard within 35 s |
| T2 | My single-page app counts navigations | `history.pushState` to a new path sends one page view; a change of query string alone does not |
| T3 | I can track a custom event with properties | `mieru('signup', {props: {plan: 'pro'}})` sends one event with `p.plan = "pro"`; calls made before the script loaded are sent once it loads |
| T4 | Automated browsers aren't counted | With `navigator.webdriver = true` the script sends nothing |

### Ingest

| ID | Story | Accepted when |
|---|---|---|
| I1 | Only my registered sites are counted | An event for an unknown domain gets `202` with `X-Mieru-Dropped: unknown_site` and isn't stored |
| I2 | Bots, spam and floods don't pollute my numbers | Known bot user agents, spam referrers and over-limit traffic are dropped and counted per reason |
| I3 | I see where visitors come from and what they use | Each stored event has country, device, browser, OS, source and UTM tags |
| I4 | Visits are grouped sensibly | Events from one visitor less than 30 minutes apart are one session; a 31-minute gap starts a new one; a session that crosses midnight UTC stays one session |

### Dashboard

| ID | Story | Accepted when |
|---|---|---|
| D1 | I see the headline numbers for any range | Unique visitors, visits, page views, bounce rate and visit duration for today, 7d, 30d, month, 12 months and custom ranges, in the site's timezone |
| D2 | I see the trend | A chart by hour (ranges up to 2 days) or by day |
| D3 | I see what drives traffic | Top sources, UTM tags, pages, entry and exit pages, countries, devices, browsers and OS, 10 rows each with "show more" |
| D4 | I see who is here now | "Current visitors" (last 5 minutes) refreshes every 30 s without a reload |
| D6 | I can drill down | Clicking a breakdown row filters the whole dashboard; the filters live in the URL, so a link reproduces the view |

### Accounts

| ID | Story | Accepted when |
|---|---|---|
| A1 | I can sign up and come back | Sign up, verify the email by link, log in, log out; the session survives a browser restart for 30 days and ends at once on logout |
| A2 | I can add a site and know it works | Adding a domain shows the snippet; "is it installed?" turns green after the first event arrives |
| A7 | I can get back in when I forget my password | "Forgot password?" on the login page emails a link that works once, for an hour, and never tells whether an address has an account; the new password it sets logs me in, and every earlier session ends |

### Operations and privacy

| ID | Story | Accepted when |
|---|---|---|
| OPS1 | As the operator, I deploy without losing events | A deploy under steady traffic loses nothing: the counts sent and stored match |
| OPS2 | I can recover from a lost server | Last night's backups restore into empty databases, and the row counts match |
| SEC1 | As a visitor, I'm not identified | No IP address or raw user agent appears in Redis, ClickHouse, Postgres or the logs after events are processed |

---

## MVP scope

**In:** T1-T4, I1-I4, D1-D4, D6, A1, A2, A7, OPS1, OPS2 and SEC1. Mieru is deployed on one server, loses no events across deploys, is backed up and monitored.

**Not in:** billing, quotas and email alerts; every account works without limits.

**Non-goals,** now and later:
- Tracking individuals across days, devices or sites.
- Error tracking, uptime checks, session replay. The ingest path leaves room for them; nothing is built.
- Revenue attribution, Google Analytics import, Search Console.
- High availability: one server, best effort.
- Real payments: Stripe stays in test mode.
- Any AI feature in the product.

---

## Success criteria

**The MVP**
- Mieru runs on my own sites and on at least three outside sites.
- It has a public URL and a demo account with seeded data.
- CI is green: lint, types, unit, integration and end-to-end tests, and the script size check.
- No events are lost across a deploy, and a backup has been restored at least once.

**After the MVP**
- Load-test numbers in the README: sustained events/s, p99 ingest latency, dashboard p95, all on one 2 vCPU / 4 GB server.
- A 2-minute demo video.

---

## Launch plan

| When | What | Measure |
|---|---|---|
| Before the launch | Mieru on my own sites (blog, portfolio) | Events arriving, no drops except bots |
| MVP launch (roadmap M4) | 3-5 friendly outside users (friends' sites, dev communities) | Install time, first questions, bugs reported |
| After the MVP | A public launch post (Indie Hackers, a dev community, LinkedIn); Mieru tracks its own landing page | Sign-ups, sites added, sites with data after 24 h |

Feedback goes into GitHub issues with the `feedback` label, each answered within a day. **The funnel to watch,** with Mieru tracking itself: landing page view, sign-up, site added, first event received. Most people drop at the last step, hence the "is it installed?" check.

---

## After the MVP

None of this is built, except D8's comparison (T38). The order is in [roadmap.md](roadmap.md), "After the MVP"; each item gets task ids when it's next.

### Stories

| ID | Story | Accepted when |
|---|---|---|
| D5 | I measure what matters | I mark an event name or a page path as a goal and see conversions and the conversion rate |
| D7 | I can share publicly | A secret link shows a read-only dashboard without login; revoking it breaks the link |
| D8 | I can compare, export and automate | Comparison with the previous period on the top numbers (built in T38: the API's `compare=previous_period`); CSV export of any breakdown; a read-only Stats API with API keys |
| D9 | I can ask my AI assistant | I connect Claude, ChatGPT or Cursor to Mieru, ask about a site's traffic and get the dashboard's numbers; the assistant can only read, and revoking its access stops it at once |
| A3 | I know my limits | Settings show events used this month against the plan's quota, and sites used against the site limit |
| A4 | I can upgrade and cancel | Stripe Checkout (test mode) upgrades the plan within a minute of payment; the customer portal cancels it |
| A5 | I hear about spikes and get a summary | A spike alert fires once when current visitors pass my threshold (not again within an hour); a weekly report arrives on Monday morning in my timezone |
| A6 | I choose where alerts go | One or more email addresses, each verified before use |

**Stretch,** with no place in the order yet: outbound link, file download and 404 tracking; scroll depth; per-site block rules (IP, country, page); team invites; a "no data for 24 hours" alert; funnels; a guide to proxying the script through the customer's domain.

### Plans and limits

Prices are test-mode only: the point is the metering and billing machinery, not revenue.

| Plan | Events / month | Sites | Price |
|---|---|---|---|
| Free | 10,000 | 1 | 0 |
| Starter | 100,000 | 3 | $9 |
| Pro | 1,000,000 | 10 | $19 |

- Plans are defined in code (`mieru.services.plans`), not in the database, so a price change is a reviewed commit.
- Usage counts accepted events per organization per calendar month (UTC).
- **At 80% and 100%** of the quota: email the owner and show a banner. Data is still collected.
- **At 150%:** the site's status becomes `over_quota`, and ingest drops new events with that reason until the next month or an upgrade. A good traffic day shouldn't lose a customer's data; the hard cap protects the operator's bill.
- Upgrades apply as soon as Stripe's webhook arrives; downgrades at the end of the billing period.
- ClickHouse is the source of truth for counts; a nightly job reconciles the Redis counter against it.

### Alerts

| Rule | Checked | Fires when | Repeat protection |
|---|---|---|---|
| Spike | Every minute | Current visitors (unique visitors in the last 5 minutes) reach the site's threshold | One-hour cooldown per rule |
| Weekly report | Mondays 08:00 in the site's timezone | Always, if enabled | One per site per week |

One query a minute computes current visitors for all sites with a spike rule.
