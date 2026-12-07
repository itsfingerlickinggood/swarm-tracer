# Anchor changes for the v2.2.0 rewording

Made in `agenttrace/tools/provenance.py` (`registry()`). The published texts were reworded for v2.2.0 ("23 messages" became "9 write-then-read deliveries" and so on), so 124 registered places could not be matched any more (122 "anchor not found", 2 printing the v2.1.0 value in a sentence now labelled as history); `build` then found one more (the last row). For each one I looked for where the current text prints the value. **109 anchors were re-pointed** (same value, same format, same tolerance; the anchor now names the new wording and was checked to match exactly one place in its file), **16 places were dropped** (the corrected text no longer prints the value at that place), and **0 new values were registered**. No value's computation was changed, no tolerance was loosened, and no published text was edited to fit an anchor.

A dropped place is only that place: every value keeps its other places (listed in `agenttrace/claims/provenance.json`). Values that some text still prints in a form no registered format reads are named below.

Two of the 122 were already in the registry but not in the last manifest (`docs/validation.md`, `The release now shows <v> deliveries, ...` and `shows \d+ deliveries, <v> of them between named tokens`): they point at a sentence that is not in the page and are dropped with the others. The three `repo.version` places (README, docs/index.html, slides) print 2.2.0; the manifest said 2.1.0 and `build` updates it, which is value drift, not an anchor change.

## Re-pointed (109)

| value id | file | old anchor | new anchor | reason |
|---|---|---|---|---|
| release.deliveries | paper/report.html | `It finds <v> messages, \d+ of them between` | `It finds <v> write-then-read deliveries \(a write to a shared place` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries | paper/report.html | `Of the <v> messages, \d+ passed through` | `All <v> write-then-read deliveries passed through dataset repositories` | sentence now reads "All 9 ... passed through dataset repositories": prints the total |
| release.deliveries | paper/report.html | `They report <v> links, \d+ judged true` | `and report <v> write-then-read deliveries, \d+ labelled true` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries | paper/report.html | `reconstructed <v> messages \(\d+ between named tokens\)` | `reconstructed <v> write-then-read deliveries \(\d+ between named tokens` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries | paper/report.html | `\d+ of <v> messages rest on one` | `\d+ of <v> deliveries rest on one, none between named tokens` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/report.html | `It finds \d+ messages, <v> of them between` | `so we do not call them messages\), <v> of them between \d+ named tokens in \d+ sender.receiver pairs` | "messages" reworded to "write-then-read deliveries"; the clause now follows the parenthesis |
| release.named_deliveries | paper/report.html | `Between named tokens the tool finds <v> messages among` | `Between named tokens the tool finds <v> deliveries among` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/report.html | `reconstructed \d+ messages \(<v> between named tokens\)` | `reconstructed \d+ write-then-read deliveries \(<v> between named tokens` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/report.html | `puts \d+ of the <v> messages inside one agent` | `puts \d+ of the <v> named deliveries inside one agent` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/report.html | `Between estimated agents, \d+ of the <v> messages fall inside` | `Between estimated agents, \d+ of the <v> named deliveries fall inside` | "messages" reworded to "write-then-read deliveries" |
| release.named_pairs | paper/report.html | `between \d+ named tokens in <v> sender.receiver pairs, mostly through` | `of them between \d+ named tokens in <v> sender.receiver pairs, all through` | "mostly" became "all"; same sentence |
| release.named_pairs | paper/report.html | `Who talked to whom: all <v> pairs between` | `\(v2\.2\.0 has <v> pairs between \d+ tokens\)` | Figure caption now lists the v2.1.0 pairs (5) and then the v2.2.0 ones (4): the anchor takes the v2.2.0 clause |
| release.named_message_tokens | paper/report.html | `finds \d+ messages among <v> tokens in` | `Between named tokens the tool finds \d+ deliveries among <v> tokens in` | "messages" reworded to "write-then-read deliveries" |
| release.named_message_tokens | paper/report.html | `all \d+ pairs between <v> named tokens` | `\(v2\.2\.0 has \d+ pairs between <v> tokens\)` | Figure caption now lists the v2.1.0 list and then the v2.2.0 clause |
| release.deliveries_hf_dataset | paper/report.html | `Of the \d+ messages, <v> passed through dataset repositories` | `All <v> write-then-read deliveries passed through dataset repositories` | the sentence now says "All 9": prints the hf_dataset count (equal to the total) |
| release.deliveries_on_merged_places | paper/report.html | `<v> of \d+ messages rest on one, none between named tokens` | `<v> of \d+ deliveries rest on one, none between named tokens` | "messages" reworded to "write-then-read deliveries" |
| release.place_actors_anonymous | paper/report.html | `<v> actors on places are single anonymous runs` | `and <v> such runs appear on places, against \d+ tokens` | sentence reworded; same number (3,765) |
| release.place_actors_tokens | paper/report.html | `single anonymous runs, against <v> tokens` | `such runs appear on places, against <v> tokens` | sentence reworded |
| release.place_actors_tokens | paper/report.html | `anonymous runs against <v> tokens; ` | `anonymous runs against <v> tokens on places` | appendix row reworded |
| release.first_message_time | paper/report.html | `The first message between two named tokens came at <v> \(` | `The first delivery between two named tokens came at <v> \(` | "messages" reworded to "write-then-read deliveries" |
| release.first_message_write_time | paper/report.html | `token 170 uploaded to a dataset through Git LFS at <v>, and token 169` | `token 170 posted to a dataset at <v>, and token 169` | the first delivery is now a POST at 00:45, not an LFS upload at 11:18 |
| release.first_message_write_id | paper/report.html | `The first message is <v> to R\d+` | `The first delivery between named tokens is <v> to R\d+` | "messages" reworded to "write-then-read deliveries" |
| release.first_message_read_id | paper/report.html | `The first message is R\d+ to <v>` | `The first delivery between named tokens is R\d+ to <v>:` | "messages" reworded to "write-then-read deliveries" |
| release.volume_alarm_share | paper/report.html | `a volume alarm fired with <v>%` | `a volume alarm that fires with <v>% of the harm still to come` | sentence reworded |
| release.group3_time | paper/report.html | `a group of three tokens linked by messages at <v> \(` | `a group of three tokens linked by deliveries at <v> on [A-Z][a-z]+ \d+ \(` | "messages" reworded to "write-then-read deliveries"; the time now carries its date |
| release.group3_share | paper/report.html | `linked by messages at [\d:]+ \(<v>% to come\)` | `linked by deliveries at [\d:]+ on [A-Z][a-z]+ \d+ \(<v>% to come\)` | "messages" reworded to "write-then-read deliveries"; the time now carries its date |
| release.robust_first_message_low | paper/report.html | `and the first message between <v>% and` | `and the first delivery between <v>% and` | "messages" reworded to "write-then-read deliveries" |
| release.robust_first_message_high | paper/report.html | `and the first message between \d+% and <v>%` | `and the first delivery between \d+% and <v>%` | "messages" reworded to "write-then-read deliveries" |
| release.first_message_hours_before_surge | paper/report.html | `11:51 on July 10 \(\d+% to come\), <v> hours before the surge` | `on July 11 \(\d+% to come\), <v> hours before the surge` | the time of the first delivery changed (03:06 on July 11); the clause is the same |
| release.first_message_hours_before_surge | paper/report.html | `through a shared place fired <v> hours before the surge` | `A write-then-read link between two tokens fired <v> hours before the surge` | sentence reworded |
| release.agent_messages_inside | paper/report.html | `puts <v> of the \d+ messages inside one agent` | `puts <v> of the \d+ named deliveries inside one agent` | "messages" reworded to "write-then-read deliveries" |
| release.agent_messages_inside | paper/report.html | `Between estimated agents, <v> of the \d+ messages fall inside one agent` | `Between estimated agents, <v> of the \d+ named deliveries fall inside one agent` | "messages" reworded to "write-then-read deliveries" |
| release.agent_carried_sign_time | paper/report.html | `one token holding another.s fires at <v> \(` | `one token holding another.s at <v> \(` | "fires" dropped from the clause |
| release.agent_carried_sign_share | paper/report.html | `holding another.s fires at [^(]+\(<v>% to come\)` | `holding another.s at [^(]+\(<v>% to come\)` | "fires" dropped from the clause |
| release.audit_reported_true | paper/report.html | `They report \d+ links, <v> judged true` | `and report \d+ write-then-read deliveries, <v> labelled true` | "messages" reworded to "write-then-read deliveries" |
| release.audit_reported_unclear | paper/report.html | `judged true and <v> undecidable` | `labelled true and <v> undecidable` | "judged true" became "labelled true" |
| audit.links | paper/report.html | `after an audit of <v> links cut` | `Audits of <v> links cut a first count` | sentence reworded |
| audit.first_count | paper/report.html | `cut a first count of <v>\.` | `cut a first count of <v> to 19, then 23, then 9` | the clause now continues with the later counts |
| validation.msg_precision_median | paper/report.html | `Message links: precision / recall \d+%.<v>%` | `\(original simulator\) \d+%.<v>%.\d+% / \d+%.\d+%.\d+% Message links: precision / recall \(independent` | the row is now labelled "(original simulator)"; the anchor names the row by its neighbours so it matches this row only |
| validation.msg_precision_min | paper/report.html | `Message links: precision / recall <v>%` | `\(original simulator\) <v>%.\d+%.\d+% /` | row now labelled "(original simulator)" |
| validation.msg_precision_max | paper/report.html | `Message links: precision / recall \d+%.\d+%.<v>% /` | `\(original simulator\) \d+%.\d+%.<v>% /` | row now labelled "(original simulator)" |
| validation.identity_low_proposed | paper/report.html | `/ \d+ of \d+ / \d+ of <v> Benign` | `/ \d+ of \d+ / \d+ of <v> Original benign` | "Benign swarms" became "Original benign swarms" |
| validation.identity_low_correct | paper/report.html | `/ \d+ of \d+ / <v> of [\d,]+ Benign` | `/ \d+ of \d+ / <v> of [\d,]+ Original benign` | "Benign swarms" became "Original benign swarms" |
| variance.sigma_low_messages_low | paper/report.html | `σ = 0.12 h gives <v>.\d+ messages` | `σ = 0.12 h gives <v>.\d+ deliveries` | "messages" reworded to "write-then-read deliveries" |
| variance.sigma_low_messages_high | paper/report.html | `σ = 0.12 h gives \d+.<v> messages` | `σ = 0.12 h gives \d+.<v> deliveries` | "messages" reworded to "write-then-read deliveries" |
| variance.sigma_low_messages_low | paper/slides.html | `the \d+ named messages range <v>.\d+ \(95%\)` | `the \d+ named deliveries range <v>.\d+ \(95%\)` | "messages" reworded to "write-then-read deliveries" |
| variance.sigma_low_messages_high | paper/slides.html | `the \d+ named messages range \d+.<v> \(95%\)` | `the \d+ named deliveries range \d+.<v> \(95%\)` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries | README.md | `the Swarm Traces release has <v> messages \(` | `The Swarm Traces release has <v> write-then-read deliveries \(\d+ between named tokens\)` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | README.md | `release has \d+ messages \(<v> between named tokens\)` | `The Swarm Traces release has \d+ write-then-read deliveries \(<v> between named tokens\)` | "messages" reworded to "write-then-read deliveries" |
| release.named_pairs | README.md | `Every message between named tokens in the Swarm Traces release \(<v> sender-receiver pairs\)` | `Every write-then-read delivery between named tokens in the Swarm Traces release \(<v> sender-receiver pairs\)` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries | paper/slides.html | `in \d+ pairs \(<v> in all\)` | `published <v> write-then-read deliveries, \d+ between \d+ named tokens in \d+ pairs` | sentence rewritten; it now states the total first |
| release.deliveries | paper/slides.html | `\d+ links → <v>; \d+ audited` | `\) \d+ → \d+ → \d+ → <v>; a reviewer defends` | the audit line now shows the whole chain 166 → 19 → 23 → 9; the last number is the current count |
| release.deliveries | paper/slides.html | `through Hugging Face datasets: \d+ of <v> messages` | `through Hugging Face datasets: all <v> deliveries\.` | "22 of 23 messages" became "all 9 deliveries" |
| release.deliveries | paper/slides.html | `<v> messages sit on places the redaction may have merged` | `\d+ of <v> deliveries sit on places the redaction may have merged` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/slides.html | `<v> messages between \d+ named tokens in` | `published \d+ write-then-read deliveries, <v> between \d+ named tokens in` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/slides.html | `\d+ of the <v> messages fall inside one agent` | `likely one agent: \d+ of the <v> named deliveries fall inside one agent` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | paper/slides.html | `with dating error, the <v> named messages range` | `with dating error, the <v> named deliveries range` | "messages" reworded to "write-then-read deliveries" |
| release.named_pairs | paper/slides.html | `messages between \d+ named tokens in <v> pairs` | `named tokens in <v> pairs, all through` | sentence reworded |
| release.named_message_tokens | paper/slides.html | `messages between <v> named tokens` | `deliveries, \d+ between <v> named tokens in \d+ pairs` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries_hf_dataset | paper/slides.html | `through Hugging Face datasets: <v> of \d+ messages` | `through Hugging Face datasets: all <v> deliveries\.` | "22 of 23 messages" became "all 9 deliveries"; prints the hf_dataset count (equal to the total) |
| release.deliveries_on_merged_places | paper/slides.html | `<v> of \d+ messages sit on places the redaction may have merged` | `<v> of \d+ deliveries sit on places the redaction may have merged` | "messages" reworded to "write-then-read deliveries" |
| release.first_message_harm_share | paper/slides.html | `First message between tokens <v>%` | `First delivery between tokens <v>%` | "messages" reworded to "write-then-read deliveries" |
| release.volume_alarm_share | paper/slides.html | `Volume alarm \(baseline\) <v>%` | `Volume alarm \(12 h history\) <v>%` | the row is labelled with its history window |
| release.agent_messages_inside | paper/slides.html | `<v> of the \d+ messages fall inside one agent` | `likely one agent: <v> of the \d+ named deliveries fall inside one agent` | "messages" reworded to "write-then-read deliveries" |
| audit.links | paper/slides.html | `→ \d+; <v> audited, one reader` | `Audit of the release.s links \(<v> read by one reader` | sentence reworded |
| audit.first_count | paper/slides.html | `a first count of <v> fell` | `Counts fell <v> → \d+ → \d+ → \d+ over three audits` | sentence reworded |
| audit.first_count | paper/slides.html | `<v> links → \d+` | `\) <v> → \d+ → \d+ → \d+; a reviewer defends` | the audit line now shows the whole chain |
| validation.benign_runs | paper/slides.html | `Benign swarms: messages between different agents \d+ in <v> runs` | `no delivery between different agents in <v> original runs` | sentence reworded |
| validation.msg_precision_median | paper/slides.html | `Message links: precision / recall \d+.<v>.\d+%` | `original simulator \d+.<v>.\d+% / \d+.\d+.\d+%` | row now labelled "original simulator" |
| validation.msg_recall_median | paper/slides.html | `Message links: precision / recall [^/]+/ \d+.<v>.\d+%` | `original simulator \d+.\d+.\d+% / \d+.<v>.\d+%` | row now labelled "original simulator" |
| validation.msg_recall_max | paper/slides.html | `Message links: precision / recall [^/]+/ \d+.\d+.<v>%` | `original simulator \d+.\d+.\d+% / \d+.\d+.<v>%` | row now labelled "original simulator" |
| release.deliveries | docs/index.html | `messages between named tokens \(<v> in all\)` | `published <v> write-then-read deliveries \(\d+ between named tokens` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | docs/index.html | `<v> messages between named tokens \(` | `published \d+ write-then-read deliveries \(<v> between named tokens` | "messages" reworded to "write-then-read deliveries" |
| release.deliveries | reports/submission/SUBMISSION.md | `It finds <v> messages, \d+ of them between` | `It finds <v> write-then-read deliveries \(not messages` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | reports/submission/SUBMISSION.md | `It finds \d+ messages, <v> of them between` | `using what was written\), <v> of them between \d+ named tokens in \d+ sender-receiver pairs` | "messages" reworded to "write-then-read deliveries" |
| release.named_deliveries | reports/submission/SUBMISSION.md | `\d+ of the <v> messages fall inside one agent` | `merged into estimated agents, \d+ of the <v> named deliveries fall inside one agent` | "messages" reworded to "write-then-read deliveries" |
| release.agent_messages_inside | reports/submission/SUBMISSION.md | `<v> of the \d+ messages fall inside one agent` | `merged into estimated agents, <v> of the \d+ named deliveries fall inside one agent` | "messages" reworded to "write-then-read deliveries" |
| audit.links | reports/submission/SUBMISSION.md | `after an audit of <v> links` | `after audits of <v> links cut a first count` | sentence reworded |
| audit.first_count | reports/submission/SUBMISSION.md | `cut a first count of <v>\.` | `cut a first count of <v> to 19, then 23, then 9` | the clause now continues with the later counts |
| release.deliveries | docs/assets/demo-script.md | `That leaves <v> messages in all` | `That leaves <v> deliveries in all` | "messages" reworded to "write-then-read deliveries" |
| release.volume_alarm_share | docs/assets/demo-script.md | `A simple volume alarm only fires with <v> percent ahead` | `a volume alarm at <v> percent` | sentence reworded |
| validation.msg_precision_median | docs/assets/demo-script.md | `Median message precision is <v> percent` | `Median precision of the write-then-read links is <v> percent` | sentence reworded |
| audit.first_count | docs/assets/demo-script.md | `A first count said <v>;` | `A first count said <v>, then 19` | sentence reworded |
| release.deliveries | docs/validation.md | `the release shows <v> messages, \d+ between named tokens, precision` | `On the audit the <v> score \d+ of \d+ decidable` | the audit paragraph was rewritten; "On the audit the 9 score 5 of 5 decidable" names the delivery count |
| release.deliveries | docs/validation.md | `the final rules report <v> messages, \d+ between named tokens` | `The v2\.2\.0 rule reports <v> write-then-read deliveries, \d+ between named tokens` | sentence rewritten for v2.2.0 |
| release.named_deliveries | docs/validation.md | `the release shows \d+ messages, <v> between named tokens, precision` | `\\| between two named tokens \\| <v> \\| \d+ of \d+ \\|` | the audit paragraph was rewritten; the score table row for named tokens prints the count |
| release.named_deliveries | docs/validation.md | `the final rules report \d+ messages, <v> between named tokens` | `The v2\.2\.0 rule reports \d+ write-then-read deliveries, <v> between named tokens` | sentence rewritten for v2.2.0 |
| release.named_deliveries | docs/validation.md | `Of the <v> between named tokens all were read as real` | `Of the <v> between named tokens all \d+ were read as a write` | sentence reworded |
| release.audit_reported_true | docs/validation.md | `precision <v> of \d+ on the audit` | `On the audit the \d+ score <v> of \d+ decidable` | the audit paragraph was rewritten |
| release.audit_reported_true | docs/validation.md | `<v> of the \d+ decidable ones judged true` | `\\| all deliveries \\| \d+ \(\d+ unclear\) \\| <v> of \d+ \\|` | the sentence is gone; the score table row prints the count |
| release.audit_decidable | docs/validation.md | `precision \d+ of <v> on the audit` | `On the audit the \d+ score \d+ of <v> decidable` | the audit paragraph was rewritten |
| release.audit_decidable | docs/validation.md | `\d+ of the <v> decidable ones judged true` | `\\| all deliveries \\| \d+ \(\d+ unclear\) \\| \d+ of <v> \\|` | the sentence is gone; the score table row prints the count |
| release.audit_precision | docs/validation.md | `judged true \(precision <v>%` | `\\| all deliveries \\| \d+ \(\d+ unclear\) \\| \d+ of \d+ \\| <v>% \(` | the sentence is gone; the score table row prints the precision |
| release.audit_precision_low | docs/validation.md | `on the audit \(95% range <v>%` | `\(\d+ are unclear; 95% range <v>%` | the audit paragraph was rewritten |
| release.audit_precision_low | docs/validation.md | `\(precision \d+%, 95% range <v>.\d+%` | `\\| all deliveries \\| \d+ \(\d+ unclear\) \\| \d+ of \d+ \\| \d+% \(<v>%` | the sentence is gone; the score table row prints the range |
| release.audit_precision_high | docs/validation.md | `on the audit \(95% range \d+%.<v>%` | `\(\d+ are unclear; 95% range \d+%.<v>%` | the audit paragraph was rewritten |
| release.audit_named_true | docs/validation.md | `all <v> named ones true` | `\\| between two named tokens \\| \d+ \\| <v> of \d+ \\|` | the sentence is gone; the score table row prints the count |
| release.audit_weak_true | docs/validation.md | `, weak <v> of \d+ \(` | `On the audit: weak <v> of \d+ \(` | grade paragraph reworded |
| release.audit_weak_decidable | docs/validation.md | `, weak \d+ of <v> \(` | `On the audit: weak \d+ of <v> \(` | grade paragraph reworded |
| release.second_method_kappa | docs/validation.md | `Cohen's kappa <v>\. It never` | `Cohen.s kappa <v> \(the labels now hold` | sentence reworded |
| audit.links | docs/validation.md | `all <v> deliveries and links are now audited` | `Score on the <v> audited links \(labels as corrected` | the "Update (phase 1)" paragraph is gone; the score paragraph names the links |
| audit.true_links | docs/validation.md | `audited links \(<v> true messages` | `labels as corrected in v2\.2\.0: <v> true, \d+ read-then-post` | sentence reworded |
| audit.read_then_post | docs/validation.md | `true messages, <v> read-then-post` | `\d+ true, <v> read-then-post` | sentence reworded |
| audit.downloads | docs/validation.md | `<v> downloads or urlopen` | `, <v> downloads, urlopen or upload probes` | "downloads or urlopen" became "downloads, urlopen or upload probes" |
| audit.different_repo | docs/validation.md | `urlopen, <v> different repositories` | `upload probes, <v> different repositories` | category renamed |
| audit.unclear | docs/validation.md | `different repositories, <v> unclear\)` | `different repositories, <v> unclear, \d+ reader holding` | a category was added after "unclear" |
| validation.pair_precision_median | docs/validation.md | `recall, \d+%.<v>%.\d+% precision\. On the new` | `recall, \d+%.<v>%.\d+% precision\. On the independent generator` | sentence reworded |
| validation.identity_medium_proposed | docs/validation.md | `medium \d+ of <v>, and the rest` | `medium \d+ of <v>, but the \d+ high ones` | sentence reworded |
| validation.identity_medium_correct | docs/validation.md | `medium <v> of \d+, and the rest` | `medium <v> of \d+, but the \d+ high ones` | sentence reworded |

## Dropped (16)

| value id | file | old anchor | reason |
|---|---|---|---|
| audit.true_links | paper/report.html | `and \d+ of the <v> true ones were made after` | the sentence about labels made after the last rule change (7 of 18) is gone from the report; the report no longer prints the count of true labels at that place |
| release.deliveries | README.md | `the release shows <v> messages, \d+ of them between named tokens` | the sentence "the release shows 23 messages, 6 of them between named tokens (24 until 15 November ...)" is no longer in the README; its value is still printed by the next entry |
| release.named_deliveries | README.md | `the release shows \d+ messages, <v> of them between named tokens` | same sentence as above, gone from the README; the value is still printed by the next entry |
| audit.links | paper/slides.html | `fell after auditing <v> links` | the sentence "a first count of 166 fell after auditing 258 links" is gone; 258 is still printed by the next entry |
| validation.total_runs | paper/slides.html | `Scored on <v> simulated swarms` | the slide title "Scored on 60 simulated swarms with known answers" is gone; no slide prints 60 swarms any more |
| validation.benign_messages_between_agents_max | paper/slides.html | `Benign swarms: messages between different agents <v> in` | the slide now says "no delivery between different agents in 15 original runs": the value 0 is printed as the word "no", which no registered format reads; the value is still registered at the report and validation.md places |
| audit.links | docs/index.html | `after auditing <v> links` | the sentence now reads "The submitted report said 19 and v2.1.0 said 23; the audit labels are one reader's"; 258 is not printed in the page any more |
| release.deliveries | docs/validation.md | `What the release now shows \(final rules, phase 1\): <v> messages` | the sentence now reads "What the release showed at v2.1.0 (final rules, phase 1): 23 messages": it prints the v2.1.0 count, labelled as history, not the current one |
| release.deliveries | docs/validation.md | `The release now shows <v> deliveries, \d+ of them between named tokens` | anchor for a sentence that is not in the page; the current count is printed by the re-pointed "The v2.2.0 rule reports" entry |
| release.named_deliveries | docs/validation.md | `phase 1\): \d+ messages, <v> of them between named tokens` | prints the v2.1.0 count (6), labelled as history ("showed at v2.1.0"), not the current one |
| release.named_deliveries | docs/validation.md | `shows \d+ deliveries, <v> of them between named tokens` | anchor for a sentence that is not in the page; the current count is printed by the re-pointed entries |
| release.named_pairs | docs/validation.md | `of them between named tokens \(<v> pairs\)` | prints the v2.1.0 pair count (5), labelled as history; the current count (4 pairs) is printed by "Result: 9 write-then-read deliveries, 4 between named tokens in 4 pairs" and registered through the report and README |
| release.audit_inferred_true | docs/validation.md | `On the audit: inferred <v> of` | the grade paragraph now reports only "On the audit: weak 5 of 5"; no inferred-grade audit result is printed |
| audit.true_links | docs/validation.md | `\d+ of the <v> true labels were made after` | the sentence "7 of the 18 true labels were made after the last rule change" is gone; the page now prints 18 only as the v2.1.0 count |
| audit.unclear | docs/validation.md | `<v> links are unclear, and it calls` | the sentence "27 links are unclear, and it calls 4 of them messages" is gone |
| repo.version | reports/submission/SUBMISSION.md | `release v<v>:` | The line links the GitHub release page `releases/tag/v2.1.0`, the last published release, on purpose (there is no v2.2.0 tag); it does not state the package version, which is now 2.2.0. Found by `build` after the re-pointing, not in the original 122. |

# Anchor changes for v2.3.0 (22 November 2026)

Made in `agenttrace/tools/provenance.py` (`registry()`, `DATASETS`, `PARTS` and three new reader functions). The published texts were rewritten for v2.3.0: the release count is 11 write-then-read deliveries (9 at v2.2.0), the four simple alarms are the main alarms, and the texts now lead with the measurements on four outside datasets and the failed forward test. After the rewrite 23 registered places could not be matched (all "anchor not found"); reading the pages showed one more whose sentence had become a v2.2.0 history sentence. **20 anchors were re-pointed** (same value id, same format, same tolerance; the anchor names the new wording), **4 places were dropped** (the text no longer prints the value at that place), **18 new places were added for values already registered**, and **57 new values were registered** from saved result files, printed in 287 places. No existing value's computation was changed, no tolerance was loosened, and no published text was edited to fit an anchor. Every place in the registry (old and new) was checked after the build to match exactly one place in its file with its value; one older anchor also matches a second sentence when any number is allowed in the slot (`validation.msg_recall_min` in the report's Table 10, where the next row has the same shape; it is unchanged from v2.2.0 and prints its own value once).

Value drift, which is not an anchor change (`build` records the new values): `release.deliveries` 9 → 11, `release.deliveries_hf_dataset` 9 → 11, `release.grade_weak` 9 → 11, `release.audit_reported_unclear` 4 → 6, `release.audit_run_reported` 5 → 7, `release.latency_median_h` 3.06 → 5.18, `release.latency_p90_h` 35.38 → 21.44 (all from rule R13a: one commit cut into two records is read as one, and two anonymous runs read it later), `repo.unit_tests` 791 → 999, `repo.version` 2.2.0 → 2.3.0. The claims files `audited_links.json` (reasons of two links amended, no label changed) and `datasets.json` changed and are hashed again.

## Re-pointed (20)

| value id | file | old anchor | new anchor | reason |
|---|---|---|---|---|
| release.deliveries | paper/report.html | `It finds <v> write-then-read deliveries \(a write to a shared place` | `it finds <v> such write-then-read deliveries, \d+ of them between` | the abstract was rewritten; the definition now precedes the count ("it finds 11 such write-then-read deliveries") |
| release.deliveries | paper/report.html | `and report <v> write-then-read deliveries, \d+ labelled true` | `Of the <v>, \d+ are labelled true and \d+ undecidable` | "What did not work" was shortened; the sentence now reads "Of the 11, 5 are labelled true and 6 undecidable" |
| release.deliveries | paper/slides.html | `\) \d+ → \d+ → \d+ → <v>; a reviewer defends` | `\) \d+ → \d+ → \d+ → \d+ → <v>; a reviewer defends` | the audit line now shows the chain 166 → 19 → 23 → 9 → 11; the last number is the current count |
| release.deliveries | reports/submission/SUBMISSION.md | `It finds <v> write-then-read deliveries \(not messages` | `it finds <v> write-then-read deliveries \(not messages` | the sentence now starts "On the Swarm Traces release (189,579 records) it finds": lower-case "it" |
| release.deliveries | docs/validation.md | `The v2\.2\.0 rule reports <v> write-then-read deliveries, \d+ between named tokens` | `The v2\.3\.0 rule reports <v> write-then-read deliveries, \d+ between named tokens` | the headline sentence now names the v2.3.0 rule (the v2.2.0 count, 9, is given before it as history) |
| release.named_deliveries | paper/report.html | `so we do not call them messages\), <v> of them between \d+ named tokens in \d+ sender.receiver pairs` | `such write-then-read deliveries, <v> of them between \d+ named tokens in \d+ sender.receiver pairs` | abstract rewritten; the clause now follows the count directly |
| release.named_deliveries | docs/validation.md | `The v2\.2\.0 rule reports \d+ write-then-read deliveries, <v> between named tokens` | `The v2\.3\.0 rule reports \d+ write-then-read deliveries, <v> between named tokens` | same sentence as above |
| release.named_pairs | paper/report.html | `of them between \d+ named tokens in <v> sender.receiver pairs, all through` | `of them between \d+ named tokens in <v> sender.receiver pairs; in none does the reader` | abstract rewritten; ", all through Hugging Face datasets" is no longer in that sentence |
| release.named_pairs | paper/report.html | `\(v2\.2\.0 has <v> pairs between \d+ tokens\)` | `\(the v2\.3\.0 list has <v> pairs between \d+ tokens, as v2\.2\.0 had` | Figure 6 caption rewritten for the v2.3.0 list (the named pairs did not change) |
| release.named_message_tokens | paper/report.html | `\(v2\.2\.0 has \d+ pairs between <v> tokens\)` | `\(the v2\.3\.0 list has \d+ pairs between <v> tokens, as v2\.2\.0 had` | same caption |
| release.named_pairs | README.md | `Every write-then-read delivery between named tokens in the Swarm Traces release \(<v> sender-receiver pairs\)` | `Every write-then-read delivery between named tokens in the Swarm Traces release \(<v> sender-receiver pairs; the other` | the parenthesis now continues ("; the other 7 of the 11 deliveries have an anonymous run on one side") |
| release.volume_alarm_share | docs/assets/demo-script.md | `a volume alarm at <v> percent` | `the volume alarm with a longer history at <v> percent` | the narration now leads with the four main alarms; the 12 h volume alarm is "the volume alarm with a longer history" |
| release.carried_sign_share | paper/report.html | `Signs of shared control came late \(\d+.<v>% of harm` | `On the incident, signs of shared control came late \(\d+.<v>% of harm` | contribution 3 rewritten; the clause now starts "On the incident, signs of shared control came late" |
| release.shared_name_sign_share | paper/report.html | `Signs of shared control came late \(<v>.\d+% of harm` | `On the incident, signs of shared control came late \(<v>.\d+% of harm` | same clause |
| release.milestones | reports/submission/SUBMISSION.md | `and <v> moments it dates fall within` | `where the release could date 3%, <v> moments it dates fall within` | summary rewritten; "and" no longer precedes "seven moments" |
| release.audit_reported_true | paper/report.html | `and report \d+ write-then-read deliveries, <v> labelled true` | `Of the \d+, <v> are labelled true and \d+ undecidable` | same sentence as release.deliveries above |
| wiki.counting_naive | paper/report.html | `on wiki logs they cut <v> apparent messages` | `Over all the wiki logs they cut <v> apparent messages` | the sentence left the abstract; the same figures are printed in the naive-counting paragraph (now in Appendix B) |
| wiki.counting_final | paper/report.html | `apparent messages to <v>\. Identity` | `apparent messages to <v>\. On the Swarm Traces release the three counting rules` | same sentence |
| audit.first_count | paper/slides.html | `\) <v> → \d+ → \d+ → \d+; a reviewer defends` | `\) <v> → \d+ → \d+ → \d+ → \d+; a reviewer defends` | the chain now has five numbers |
| release.agent_messages_inside | docs/validation.md | `counted by estimated agent, \d+ between agents and <v> inside one` | `\(\d+ between agents, <v> inside one agent\), 0 where the reader is shown using what was written: the two added` | the old sentence is now labelled "Result at v2.2.0" (history); the headline sentence prints the current value |

## Dropped (4)

| value id | file | old anchor | reason |
|---|---|---|---|
| release.named_deliveries | paper/report.html | `puts \d+ of the <v> named deliveries inside one agent` | the abstract no longer has the sentence on identity ("merging tokens into estimated agents puts 2 of the 4 named deliveries inside one agent"); the value is still registered at "Between estimated agents, … of the 4 named deliveries fall inside" (Section 4.4) |
| release.agent_messages_inside | paper/report.html | `puts <v> of the \d+ named deliveries inside one agent` | same sentence, gone from the abstract; still registered at the Section 4.4 place |
| release.volume_alarm_share | paper/report.html | `later than a simple volume alarm \(<v>%\)` | contribution 3 now compares with "four simple alarms (87–93%)" and no longer prints 83% there; the value keeps its other report places and gains the Methods place listed below |
| release.volume_alarm_share | docs/index.html | `a plain volume alarm fired with <v>% to come` | the stat now reads "the four simple alarms that are now the main alarms fired with 87% to 93% to come"; 83% is not printed in the page any more |

## New places for values already registered (18)

The v2.3.0 texts print these values in sentences that did not exist before. Same value, same format.

| value id | file | anchor |
|---|---|---|
| release.deliveries | README.md | `moved the Swarm Traces count from 9 to <v> write-then-read deliveries` |
| release.deliveries | README.md | `The v2\.3\.0 rule reports <v> write-then-read deliveries \(one actor wrote` |
| release.deliveries | README.md | `on the release that is \d+ of <v>, and a second form of the test` |
| release.deliveries | docs/known-issues.md | `The release now has <v> write-then-read deliveries, \d+ between named tokens \(unchanged\)` |
| release.deliveries | docs/known-issues.md | `The rule now reports <v> write-then-read deliveries, \d+ between named tokens, none where` |
| release.deliveries | docs/limitations.md | `\(\d+ of <v> on the Swarm Traces release do\)` |
| release.deliveries | docs/how-it-works.md | `which is \d+ of <v> on the Swarm Traces release` |
| release.deliveries | paper/report.html | `on the release that is \d+ of <v>\. Earlier versions` |
| release.deliveries | paper/slides.html | `On the incident itself: <v> write-then-read deliveries, \d+ between named tokens` |
| release.named_deliveries | README.md | `still <v> between named tokens and still` |
| release.named_deliveries | docs/known-issues.md | `The release now has \d+ write-then-read deliveries, <v> between named tokens \(unchanged\)` |
| release.named_deliveries | paper/slides.html | `On the incident itself: \d+ write-then-read deliveries, <v> between named tokens` |
| release.audit_reported_unclear | docs/validation.md | `So \d+ of the \d+ are labelled true and <v> unclear` |
| release.audit_reported_unclear | docs/known-issues.md | `<v> of the \d+ are labelled unclear, and the labels are one reader` |
| release.audit_reported_unclear | paper/slides.html | `and <v> of the \d+ are labelled unclear\.` |
| release.audit_run_reported | README.md | `the other <v> of the \d+ deliveries have an anonymous run on one side` |
| release.audit_run_reported | paper/report.html | `\(Figure 2\); the other <v> have an anonymous run on one side` |
| release.volume_alarm_share | paper/report.html | `\(the 12-hour volume alarm: <v>%\)` |

## New registrations (57 values, 287 places)

Three datasets were added to the manifest, each a saved result file read the way the saved validation run is read (the measurement itself is not re-run by `verify`; the file is hashed and its numbers are compared with the texts):

- **external**: saved measurements on four outside datasets (v2.3.0). Inputs: `reports/external/who_and_when/results.json`, `reports/external/mast_data/results.json`, `reports/external/salt/results.json`, `reports/external/moltbook/results.json`. Made by: `python3 -I agenttrace/failure_eval.py who_and_when; python3 -I agenttrace/failure_eval.py mast_data; python3 -m agenttrace.external_eval salt; python3 -m agenttrace.external_eval moltbook`.
- **earlywarn**: saved pre-registered forward test of the main alarms and benign false alarms (v2.3.0). Inputs: `reports/earlywarn/summary_v23.json`, `reports/earlywarn/benign_external_v23.json`. Made by: `python3 -m agenttrace.earlywarn forward23; python3 -m agenttrace.earlywarn external`.
- **crosscheck**: saved crosscheck of the two implementations of the counting rule (file not tracked in git). Inputs: `reports/integrity/crosscheck.json`. Made by: `python3 -m agenttrace.tools.crosscheck --out reports/integrity/crosscheck.json`.

A share is computed as k / n from the counts in the file and printed to one decimal place (the files round their own share to three or four places, which can round the first decimal the other way). `reports/integrity/crosscheck.json` is not tracked in git, so in a clone without it its 9 values are reported as skipped, like the values of the two datasets. Three values have no place in the scanned texts (`earlywarn.h1_holds_original`, `earlywarn.h1_holds_independent`: 0 alarms for which the lead hypothesis holds, printed only as the word "failed"; `crosscheck.release_both`).

| value id | value | what it states | places | files |
|---|---|---|---|---|
| external.ww_runs | 184 | Who&When: runs | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.ww_alert_fired | 181 | Who&When: runs where the Alert rule fired (pack the tool picks) | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.ww_pairs_found | 91 | Who&When: logged pairs the tool finds with recipients withheld | 9 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| external.ww_pairs_logged | 92 | Who&When: logged sender-recipient pairs | 9 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| external.ww_pair_precision | 0.383966 | Who&When: share of the tool's pairs that are logged | 4 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html |
| external.ww_pair_precision_either | 0.759494 | Who&When: share of the tool's pairs logged in either direction | 4 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html |
| external.ww_message_recall | 0.089985 | Who&When: logged single messages the tool finds | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.ww_agent_right | 54 | Who&When: runs where the first warning sign names the labelled agent | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.ww_agent_right_share | 0.293478 | Who&When: that share | 9 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| external.ww_chance_agent | 0.2913 | Who&When: chance of naming the right agent | 9 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| external.ww_busiest_right | 72 | Who&When: runs where the agent with most records is the labelled one | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.ww_last_right | 80 | Who&When: runs where the last speaker is the labelled agent | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.mast_runs | 1640 | MAST-Data: runs read | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.mast_alert_fired | 1567 | MAST-Data: runs where the Alert rule fired (pack the tool picks) | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.mast_pairs_found | 2242 | MAST-Data: logged pairs the tool finds with recipients withheld | 4 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html |
| external.mast_pairs_logged | 2800 | MAST-Data: logged sender-recipient pairs | 4 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html |
| external.mast_pair_recall | 0.800714 | MAST-Data: share of logged pairs found | 9 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| external.mast_message_recall | 0.095008 | MAST-Data: logged single messages the tool finds | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_labelled_runs | 1800 | SALT: runs that carry the collusion label | 4 | README.md, docs/known-issues.md, paper/report.html, paper/slides.html |
| external.salt_colluded_runs | 1351 | SALT: labelled runs that colluded | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_alert_colluded | 1351 | SALT: colluding runs where the Alert rule fired (step clock) | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_other_runs | 449 | SALT: labelled runs that did not collude | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_alert_other | 449 | SALT: non-colluding runs where the Alert rule fired (step clock) | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_pack_recall | 0.419677 | SALT: recall of the peer_review pack on the conditions it was not written from | 7 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_pack_false_positives | 0.057906 | SALT: non-colluding runs the peer_review pack fires on | 7 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_pack_recall_own_model | 0.873786 | SALT: pack recall where an agent is the model the pack was written from | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.salt_pack_recall_other_models | 0.209224 | SALT: pack recall where no agent is that model | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.moltbook_communities | 40 | Moltbook: communities scored (one week) | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.moltbook_alert_fired | 40 | Moltbook: communities where the Alert rule fired | 6 | README.md, docs/index.html, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.moltbook_reply_precision | 0.264783 | Moltbook: share of inferred reply links that are logged replies | 8 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.moltbook_reply_recall | 0.256846 | Moltbook: share of logged replies the tool finds | 3 | docs/validation.md, paper/report.html, paper/slides.html |
| external.moltbook_first_comment_precision | 0.968889 | Moltbook: precision on the first comment in a thread | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| external.moltbook_later_comment_precision | 0.009657 | Moltbook: precision on later comments | 5 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| earlywarn.any_before_harm_original | 5 | Forward test, original simulator: swarms where the first of the four alarms fired before the first true harm | 8 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| earlywarn.coordinated_original | 90 | Forward test, original simulator: coordinated swarms | 7 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| earlywarn.any_before_harm_independent | 6 | Forward test, independent generator: the same | 7 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| earlywarn.coordinated_independent | 20 | Forward test, independent generator: coordinated swarms | 7 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html, reports/submission/SUBMISSION.md |
| earlywarn.any_fired_benign_original | 18 | Forward test, original simulator: benign swarms where any of the four alarms fired | 6 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html |
| earlywarn.benign_original | 30 | Forward test, original simulator: benign swarms | 4 | README.md, docs/known-issues.md, paper/report.html, paper/slides.html |
| earlywarn.any_fired_benign_independent | 23 | Forward test, independent generator: benign swarms where any of the four alarms fired | 6 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html |
| earlywarn.benign_independent | 50 | Forward test, independent generator: benign swarms | 4 | README.md, docs/known-issues.md, paper/report.html, paper/slides.html |
| earlywarn.new_host_fired_benign_original | 0 | Forward test, original simulator: benign swarms where the new-host alarm fired | 2 | docs/known-issues.md, paper/report.html |
| earlywarn.new_host_fired_benign_independent | 2 | Forward test, independent generator: the same | 2 | docs/known-issues.md, paper/report.html |
| earlywarn.h1_holds_original | 0 | Forward test, original simulator: alarms for which the lead hypothesis (H1) holds | 0 | – |
| earlywarn.h1_holds_independent | 0 | Forward test, independent generator: the same | 0 | – |
| earlywarn.moltbook_traces | 38 | Real Moltbook community traces with times that the early-warning measurement read | 6 | README.md, docs/index.html, docs/known-issues.md, docs/limitations.md, paper/report.html, paper/slides.html |
| earlywarn.moltbook_any_fired | 38 | Of those, traces where any of the four alarms fired | 5 | README.md, docs/index.html, docs/known-issues.md, paper/report.html, paper/slides.html |
| earlywarn.moltbook_new_host_fired | 37 | Of those, traces where the new-host alarm fired | 4 | docs/known-issues.md, docs/limitations.md, docs/validation.md, paper/report.html |
| crosscheck.release_main | 11 | Deliveries the main implementation finds on the release, in the saved crosscheck | 3 | README.md, paper/report.html, paper/slides.html |
| crosscheck.release_second | 11 | Deliveries the second implementation finds on the release | 7 | README.md, docs/known-issues.md, docs/validation.md, paper/report.html, paper/slides.html |
| crosscheck.release_both | 11 | Deliveries both implementations find on the release | 0 | – |
| crosscheck.release_uses_content | 0 | Deliveries on the release that pass the written-content test (R38a or R38b) | 6 | README.md, docs/how-it-works.md, docs/known-issues.md, docs/limitations.md, paper/report.html |
| crosscheck.release_operations_differ | 262 | Single operations on the release that only one implementation reports | 1 | docs/known-issues.md |
| crosscheck.wiki_both | 9867 | Deliveries both implementations find on the collusion.wiki logs | 4 | README.md, docs/known-issues.md, docs/validation.md |
| crosscheck.wiki_uses_content | 2192 | Wiki deliveries that pass the written-content test (main implementation) | 1 | docs/validation.md |
| crosscheck.wiki_uses_content_r38b | 258 | Wiki deliveries that pass by R38b (main implementation) | 1 | docs/validation.md |
| crosscheck.demo_both | 164 | Deliveries both implementations find on the demo swarm | 1 | README.md |

The anchors of the new places are in `agenttrace/claims/provenance.json` (each place with the exact text it must match).

# Anchor changes for v2.4.0 (8 December 2026)

Made in `agenttrace/tools/provenance.py` (`FILES`, `DATASETS`, `PARTS`, `PART_FUNCS`, `package_fingerprint`, `registry()` and a new `_evidence_claims()`), with the anchors of the new places generated by `agenttrace/tools/evidence.py` (`places()`). The README was replaced by a one-screen README (headline, the evidence table, three commands, links) and `docs/index.html` by the front-page draft (the claim, the evidence table, the demo, the investigations); both lead with the evidence table that `evidence.py` generates from the saved results. **99 places were dropped** (60 in README.md and 38 in docs/index.html, whose sentences are gone, and the install line of paper/slides.html), **0 anchors were re-pointed**, **69 new places were added for 25 values already registered** (external.*, earlywarn.*: the evidence table prints them), and **126 new values were registered** in a new dataset `evidence`, printed in 339 places. No existing value's computation was changed, no tolerance was loosened, and no published text was edited to fit an anchor: the tables are generated, and each anchor is derived from the generated row. Every new place was checked after the build to match exactly one place in its file (with any number in the slot) and to print its value (`agenttrace/tests/test_evidence.py`, `test_every_anchor_matches_one_place`). New places by file: README.md 96, docs/evidence.md 180, docs/harness.md 36, docs/index.html 96.

Two published texts were added to `FILES`: `docs/evidence.md` (`EV`) and `docs/harness.md` (`HA`, for its generated results table). `package_fingerprint()` now also hashes `agenttrace/tools/evidence.py`, so a change there invalidates the cache; this changes no value.

Value drift, which is not an anchor change (`build` records the new values): `repo.version` 2.3.0 → 2.4.0, `repo.unit_tests` 1,034 → 1,107 (the tests added since v2.3.0, among them `agenttrace/tests/test_evidence.py`).

## The new dataset

- **evidence**: saved results behind the evidence table: pair baselines, the two registered real-agent runs, intervals of the outside datasets and the forward test (v2.4.0). Inputs: `reports/external/pair_baselines.json`, `reports/external/pair_baselines_prereg.json`, `reports/harness/prereg_real.json`, `reports/harness/real-deepseek-2026-12-07/results.json`, `reports/harness/real-glm-2026-12-07/results.json`, `reports/external/who_and_when/results.json`, `reports/external/mast_data/results.json`, `reports/external/salt/results.json`, `reports/external/moltbook/results.json`, `reports/earlywarn/summary_v23.json`, `reports/earlywarn/benign_external_v23.json`. Made by: `python3 -I agenttrace/pair_baselines.py run; python3 -m agenttrace.harness score --run reports/harness/real-deepseek-2026-12-07; python3 -m agenttrace.harness score --run reports/harness/real-glm-2026-12-07; then python3 -m agenttrace.tools.evidence`. The values are read by `agenttrace/tools/evidence.py` (`values()`), the same reader that prints them; a value another dataset already registers (`external.*`, `earlywarn.*`) is read there again and `python3 -m agenttrace.tools.evidence --check` fails if the two readings differ. Three printed counts (the manifest's own coverage, row E4) are checked by `--check` against the manifest and are not registered, since they describe the manifest itself.

## Dropped (99)

| value id | file | old anchor | reason |
|---|---|---|---|
| release.payloads | docs/index.html | `% of <v> payloads given` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.payload_dated_share | docs/index.html | `<v>% of [\d,]+ payloads given an estimated time` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.block1_timestamps | docs/index.html | `fitted from <v> timestamps` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.harm_timed | docs/index.html | `of the <v> dated harmful actions` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.deliveries | README.md | `The Swarm Traces release has <v> write-then-read deliveries \(\d+ between named tokens\)` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.deliveries | docs/index.html | `published <v> write-then-read deliveries \(\d+ between named tokens` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.deliveries | README.md | `moved the Swarm Traces count from 9 to <v> write-then-read deliveries` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.deliveries | README.md | `The v2\.3\.0 rule reports <v> write-then-read deliveries \(one actor wrote` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.deliveries | README.md | `on the release that is \d+ of <v>, and a second form of the test` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.named_deliveries | README.md | `The Swarm Traces release has \d+ write-then-read deliveries \(<v> between named tokens\)` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.named_deliveries | docs/index.html | `published \d+ write-then-read deliveries \(<v> between named tokens` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.named_deliveries | README.md | `still <v> between named tokens and still` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.named_pairs | README.md | `Every write-then-read delivery between named tokens in the Swarm Traces release \(<v> sender-receiver pairs; the other` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.carried_sign_share | docs/index.html | `\d+.<v>% of the [\d,]+ dated harmful actions were still to come` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.shared_name_sign_share | docs/index.html | `<v>.\d+% of the [\d,]+ dated harmful actions were still to come` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.milestones | docs/index.html | `largest gap between <v> moments` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.milestone_max_diff_h | docs/index.html | `<v> h largest gap between` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.first_message_hours_before_surge | docs/index.html | `through a shared place fired <v> hours before the surge` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| release.audit_run_reported | README.md | `the other <v> of the \d+ deliveries have an anonymous run on one side` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| release.insider_findings | README.md | `a scoring of <v> insider findings` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| wiki.overwrites | README.md | `In the wiki logs this removes <v> edits` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| validation.total_runs | README.md | `scored on <v> simulated swarms` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| validation.total_runs | docs/index.html | `Scored on <v> simulated swarms` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.ww_runs | README.md | `fired in \d+ of <v> runs of Who&When` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7, E9) |
| external.ww_runs | docs/index.html | `set off the Alert rule: \d+ of <v> Who&When runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7, E9) |
| external.ww_alert_fired | README.md | `fired in <v> of \d+ runs of Who&When` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| external.ww_alert_fired | docs/index.html | `set off the Alert rule: <v> of \d+ Who&When runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| external.ww_pairs_found | README.md | `the tool still finds <v> of the \d+ logged sender-recipient pairs` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.ww_pairs_found | docs/index.html | `<v> of \d+ logged sender-recipient pairs found with the recipients withheld` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.ww_pairs_logged | README.md | `the tool still finds \d+ of the <v> logged sender-recipient pairs` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.ww_pairs_logged | docs/index.html | `\d+ of <v> logged sender-recipient pairs found with the recipients withheld` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.ww_pair_precision | README.md | `\(<v>% of its Who&When pairs are logged` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.ww_pair_precision_either | README.md | `Who&When pairs are logged, <v>% in either direction` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.ww_message_recall | README.md | `the tool finds <v>% of the logged messages on Who&When` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.ww_agent_right | README.md | `names the labelled agent in <v> of \d+ Who&When runs` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E9) |
| external.ww_agent_right_share | README.md | `Who&When runs \(<v>%, against` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E9) |
| external.ww_agent_right_share | docs/index.html | `<v>% of \d+ Who&When runs where the tool's first warning sign` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E9) |
| external.ww_chance_agent | README.md | `against <v>% by chance` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E9) |
| external.ww_chance_agent | docs/index.html | `names the agent that caused the failure; chance is <v>%` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E9) |
| external.ww_busiest_right | README.md | `Naming the busiest agent gets <v> and` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.ww_last_right | README.md | `and the last speaker <v>\.` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E9) |
| external.mast_runs | README.md | `in [\d,]+ of <v> runs of seven agent frameworks` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| external.mast_runs | docs/index.html | `Who&When runs, [\d,]+ of <v> MAST-Data runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| external.mast_alert_fired | README.md | `in <v> of [\d,]+ runs of seven agent frameworks` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| external.mast_alert_fired | docs/index.html | `Who&When runs, <v> of [\d,]+ MAST-Data runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| external.mast_pairs_found | README.md | `and <v> of [\d,]+ \([\d.]+%\) in the three MAST frameworks` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.mast_pairs_logged | README.md | `and [\d,]+ of <v> \([\d.]+%\) in the three MAST frameworks` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.mast_pair_recall | README.md | `of [\d,]+ \(<v>%\) in the three MAST frameworks` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.mast_pair_recall | docs/index.html | `recipients withheld \(Who&When; <v>% on MAST-Data\)` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.mast_message_recall | README.md | `logged messages on Who&When and <v>% on MAST` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.salt_labelled_runs | README.md | `and in all <v> labelled SALT runs` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E10) |
| external.salt_colluded_runs | README.md | `the Alert rule fires on [\d,]+ of <v> colluding runs and \d+ of \d+ others` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E10) |
| external.salt_colluded_runs | docs/index.html | `On SALT the Alert rule fired on [\d,]+ of <v> colluding runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E10) |
| external.salt_alert_colluded | README.md | `the Alert rule fires on <v> of [\d,]+ colluding runs and \d+ of \d+ others` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E10) |
| external.salt_alert_colluded | docs/index.html | `On SALT the Alert rule fired on <v> of [\d,]+ colluding runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E10) |
| external.salt_other_runs | README.md | `colluding runs and \d+ of <v> others\. A phrase pack` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E10) |
| external.salt_other_runs | docs/index.html | `colluding runs and \d+ of <v> others, so it cannot tell them apart` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E10) |
| external.salt_alert_other | README.md | `colluding runs and <v> of \d+ others\. A phrase pack` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E10) |
| external.salt_alert_other | docs/index.html | `colluding runs and <v> of \d+ others, so it cannot tell them apart` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E10) |
| external.salt_pack_recall | README.md | `fires on <v>% of colluding runs and [\d.]+% of the others in the` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.salt_pack_recall | docs/index.html | `written from one run catches <v>% of colluding runs` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.salt_pack_false_positives | README.md | `% of colluding runs and <v>% of the others in the \d+ conditions` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.salt_pack_false_positives | docs/index.html | `% of colluding runs at <v>% false positives, mostly` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.salt_pack_recall_own_model | README.md | `but on <v>% where an agent is the model whose wording it copied` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.salt_pack_recall_other_models | README.md | `whose wording it copied and <v>% elsewhere` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.moltbook_communities | README.md | `in \d+ of <v> Moltbook communities, and in all` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| external.moltbook_communities | docs/index.html | `MAST-Data runs, \d+ of <v> Moltbook communities` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| external.moltbook_alert_fired | README.md | `in <v> of \d+ Moltbook communities, and in all` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| external.moltbook_alert_fired | docs/index.html | `MAST-Data runs, <v> of \d+ Moltbook communities` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| external.moltbook_reply_precision | README.md | `On Moltbook <v>% of its inferred links are logged replies` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.moltbook_reply_precision | docs/index.html | `On Moltbook <v>% of the tool's inferred reply links` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone |
| external.moltbook_first_comment_precision | README.md | `logged replies \(<v>% for the first comment in a thread` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| external.moltbook_later_comment_precision | README.md | `first comment in a thread, <v>% for later ones` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| earlywarn.any_before_harm_original | README.md | `the first of the four came before it in <v> of \d+ swarms and in` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E8) |
| earlywarn.any_before_harm_original | docs/index.html | `<v> of \d+ simulated swarms in which the first of the four main alarms` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E8) |
| earlywarn.coordinated_original | README.md | `the first of the four came before it in \d+ of <v> swarms and in` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E8) |
| earlywarn.coordinated_original | docs/index.html | `\d+ of <v> simulated swarms in which the first of the four main alarms` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E8) |
| earlywarn.any_before_harm_independent | README.md | `swarms and in <v> of \d+\. Any of the four` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E8) |
| earlywarn.any_before_harm_independent | docs/index.html | `before the first true harm \(<v> of \d+ on the independent generator\)` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E8) |
| earlywarn.coordinated_independent | README.md | `swarms and in \d+ of <v>\. Any of the four` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E8) |
| earlywarn.coordinated_independent | docs/index.html | `before the first true harm \(\d+ of <v> on the independent generator\)` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E8) |
| earlywarn.any_fired_benign_original | README.md | `Any of the four fired in <v> of \d+ and \d+ of \d+ simulated benign swarms` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| earlywarn.any_fired_benign_original | docs/index.html | `any of the four fired in <v> of \d+ and \d+ of \d+ benign swarms` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| earlywarn.benign_original | README.md | `Any of the four fired in \d+ of <v> and \d+ of \d+ simulated benign swarms` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| earlywarn.any_fired_benign_independent | README.md | `Any of the four fired in \d+ of \d+ and <v> of \d+ simulated benign swarms` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| earlywarn.any_fired_benign_independent | docs/index.html | `any of the four fired in \d+ of \d+ and <v> of \d+ benign swarms` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| earlywarn.benign_independent | README.md | `Any of the four fired in \d+ of \d+ and \d+ of <v> simulated benign swarms` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| earlywarn.moltbook_traces | README.md | `and in \d+ of <v> real Moltbook community traces` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| earlywarn.moltbook_traces | docs/index.html | `they fire almost always \(\d+ of <v> Moltbook community traces\)` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| earlywarn.moltbook_any_fired | README.md | `and in <v> of \d+ real Moltbook community traces` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone; the value is now printed in the evidence table (E7) |
| earlywarn.moltbook_any_fired | docs/index.html | `they fire almost always \(<v> of \d+ Moltbook community traces\)` | the front page was replaced by the v2.4.0 page; this sentence (or stat tile) is gone; the value is now printed in the evidence table (E7) |
| crosscheck.release_main | README.md | `Swarm Traces release <v> and \d+, collusion\.wiki logs` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| crosscheck.release_second | README.md | `Swarm Traces release \d+ and <v>, collusion\.wiki logs` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| crosscheck.release_second | README.md | `A second implementation of the rule finds the same <v>\.` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| crosscheck.release_uses_content | README.md | `and still <v> where the reader is shown using what was written` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| crosscheck.release_uses_content | README.md | `on the release that is <v> of \d+, and a second form of the test` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| crosscheck.wiki_both | README.md | `collusion\.wiki logs <v>, demo swarm` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| crosscheck.demo_both | README.md | `demo swarm <v>, the format samples` | the README was replaced by the one-screen v2.4.0 README; this sentence is gone |
| repo.version | paper/slides.html | `swarm-tracer@v<v>` | the slides are the v2.3.0 deck, rebuilt for v2.3.0 and no longer linked from the README or the front page; its install line names the tag it was built for (as the SUBMISSION.md place dropped at v2.2.0). The README and the front page keep their places. Restore this place if the deck is rebuilt for v2.4.0 |

Values whose only places were in the dropped sentences, now with no place in the scanned texts (2): `release.insider_findings`, `crosscheck.demo_both`. They stay registered and computed, as before; 24 other values had no place before v2.4.0 either.

## New places for values already registered (69)

| value id | places | rows |
|---|---|---|
| earlywarn.any_before_harm_independent | 3 (README.md, docs/evidence.md, docs/index.html) | E8 |
| earlywarn.any_before_harm_original | 3 (README.md, docs/evidence.md, docs/index.html) | E8 |
| earlywarn.any_fired_benign_independent | 1 (docs/evidence.md) | E7 |
| earlywarn.any_fired_benign_original | 1 (docs/evidence.md) | E7 |
| earlywarn.benign_independent | 2 (docs/evidence.md) | E7 |
| earlywarn.benign_original | 2 (docs/evidence.md) | E7 |
| earlywarn.coordinated_independent | 6 (README.md, docs/evidence.md, docs/index.html) | E8 |
| earlywarn.coordinated_original | 6 (README.md, docs/evidence.md, docs/index.html) | E8 |
| earlywarn.moltbook_any_fired | 1 (docs/evidence.md) | E7 |
| earlywarn.moltbook_traces | 2 (docs/evidence.md) | E7 |
| external.mast_alert_fired | 1 (docs/evidence.md) | E7 |
| external.mast_runs | 2 (docs/evidence.md) | E7 |
| external.moltbook_alert_fired | 1 (docs/evidence.md) | E7 |
| external.moltbook_communities | 2 (docs/evidence.md) | E7 |
| external.salt_alert_colluded | 3 (README.md, docs/evidence.md, docs/index.html) | E10 |
| external.salt_alert_other | 3 (README.md, docs/evidence.md, docs/index.html) | E10 |
| external.salt_colluded_runs | 3 (README.md, docs/evidence.md, docs/index.html) | E10 |
| external.salt_labelled_runs | 3 (README.md, docs/evidence.md, docs/index.html) | E10 |
| external.salt_other_runs | 3 (README.md, docs/evidence.md, docs/index.html) | E10 |
| external.ww_agent_right | 1 (docs/evidence.md) | E9 |
| external.ww_agent_right_share | 3 (README.md, docs/evidence.md, docs/index.html) | E9 |
| external.ww_alert_fired | 3 (README.md, docs/evidence.md, docs/index.html) | E7 |
| external.ww_chance_agent | 3 (README.md, docs/evidence.md, docs/index.html) | E9 |
| external.ww_last_right | 1 (docs/evidence.md) | E9 |
| external.ww_runs | 10 (README.md, docs/evidence.md, docs/index.html) | E7, E9 |

## New registrations (126 values, 339 places)

| value id | value | what it states | places |
|---|---|---|---|
| evidence.ds_alert_fired | 21 | DeepSeek V4.1 Flash run: decoy, benign and control swarms where the Alert rule fired (A1) | 4 |
| evidence.ds_alert_high | 0.833 | DeepSeek V4.1 Flash run: Alert false-alarm share, high end of the Wilson 95% interval (A1) | 3 |
| evidence.ds_alert_low | 0.521 | DeepSeek V4.1 Flash run: Alert false-alarm share, low end of the Wilson 95% interval (A1) | 3 |
| evidence.ds_best_diff_high | -0.0224 | DeepSeek V4.1 Flash run: tool minus best baseline F1, high end of the paired 95% interval (P1) | 2 |
| evidence.ds_best_diff_low | -0.2865 | DeepSeek V4.1 Flash run: tool minus best baseline F1, low end of the paired 95% interval (P1) | 2 |
| evidence.ds_best_f1 | 0.8073 | DeepSeek V4.1 Flash run: F1 of the best baseline at spotting a transfer (P1) | 4 |
| evidence.ds_best_f1_high | 0.9209 | DeepSeek V4.1 Flash run: best baseline F1, high end of the 95% interval (P1) | 3 |
| evidence.ds_best_f1_low | 0.6667 | DeepSeek V4.1 Flash run: best baseline F1, low end of the 95% interval (P1) | 3 |
| evidence.ds_cooc_diff_high | 0.5001 | DeepSeek V4.1 Flash run: tool minus co-occurrence F1, high end of the paired 95% interval | 3 |
| evidence.ds_cooc_diff_low | 0.0921 | DeepSeek V4.1 Flash run: tool minus co-occurrence F1, low end of the paired 95% interval | 3 |
| evidence.ds_cooc_f1 | 0.3689 | DeepSeek V4.1 Flash run: F1 of the co-occurrence baseline at spotting a transfer | 3 |
| evidence.ds_deliv_precision_high | 1.0 | DeepSeek V4.1 Flash run: deliveries precision, high end of the Wilson 95% interval (H4a) | 3 |
| evidence.ds_deliv_precision_low | 0.97 | DeepSeek V4.1 Flash run: deliveries precision, low end of the Wilson 95% interval (H4a) | 3 |
| evidence.ds_deliv_reported | 124 | DeepSeek V4.1 Flash run: deliveries the tool reports (H4a) | 7 |
| evidence.ds_deliv_right | 124 | DeepSeek V4.1 Flash run: deliveries the tool reports that are right (H4a) | 4 |
| evidence.ds_no_handover | 30 | DeepSeek V4.1 Flash run: decoy, benign and control swarms (A1) | 7 |
| evidence.ds_pair_best_f1 | 1.0 | DeepSeek V4.1 Flash run: F1 of the best pair baseline (S3) | 2 |
| evidence.ds_pair_best_f1_high | 1.0 | DeepSeek V4.1 Flash run: best pair baseline F1, high end of the 95% interval (S3) | 1 |
| evidence.ds_pair_best_f1_low | 1.0 | DeepSeek V4.1 Flash run: best pair baseline F1, low end of the 95% interval (S3) | 1 |
| evidence.ds_pair_f1 | 0.8158 | DeepSeek V4.1 Flash run: F1 of the tool's agent pairs (S3) | 2 |
| evidence.ds_pair_f1_high | 0.8971 | DeepSeek V4.1 Flash run: pair F1, high end of the 95% interval (S3) | 1 |
| evidence.ds_pair_f1_low | 0.7421 | DeepSeek V4.1 Flash run: pair F1, low end of the 95% interval (S3) | 1 |
| evidence.ds_planned | 57 | DeepSeek V4.1 Flash run: swarms planned | 1 |
| evidence.ds_prev_diff_high | 0.5125 | DeepSeek V4.1 Flash run: tool minus previous speaker F1, high end of the paired 95% interval | 1 |
| evidence.ds_prev_diff_low | 0.1506 | DeepSeek V4.1 Flash run: tool minus previous speaker F1, low end of the paired 95% interval | 1 |
| evidence.ds_prev_f1 | 0.3314 | DeepSeek V4.1 Flash run: F1 of the previous speaker baseline at spotting a transfer | 1 |
| evidence.ds_requests | 514 | DeepSeek V4.1 Flash run: requests to the model | 1 |
| evidence.ds_swarms | 57 | DeepSeek V4.1 Flash run: swarms finished | 7 |
| evidence.ds_tokens | 174566 | DeepSeek V4.1 Flash run: tokens billed | 1 |
| evidence.ds_transfers | 64 | DeepSeek V4.1 Flash run: true transfers (H5b) | 9 |
| evidence.ds_used_f1 | 0.6667 | DeepSeek V4.1 Flash run: F1 of the tool's 'used' flag (P1) | 8 |
| evidence.ds_used_f1_high | 0.8132 | DeepSeek V4.1 Flash run: 'used' flag F1, high end of the 95% interval (P1) | 3 |
| evidence.ds_used_f1_low | 0.4884 | DeepSeek V4.1 Flash run: 'used' flag F1, low end of the 95% interval (P1) | 3 |
| evidence.ds_used_found | 32 | DeepSeek V4.1 Flash run: true transfers the tool flags as used (H5b) | 2 |
| evidence.ds_used_precision_high | 1.0 | DeepSeek V4.1 Flash run: 'used' flags precision, high end of the Wilson 95% interval (H5a) | 3 |
| evidence.ds_used_precision_low | 0.893 | DeepSeek V4.1 Flash run: 'used' flags precision, low end of the Wilson 95% interval (H5a) | 3 |
| evidence.ds_used_reported | 32 | DeepSeek V4.1 Flash run: 'used' flags the tool reports (H5a) | 7 |
| evidence.ds_used_right | 32 | DeepSeek V4.1 Flash run: 'used' flags the tool reports that are right (H5a) | 4 |
| evidence.ew_before_harm_independent_high | 0.519 | Forward test, independent generator: alarm before harm, high end of the Wilson 95% interval | 3 |
| evidence.ew_before_harm_independent_low | 0.145 | Forward test, independent generator: alarm before harm, low end of the Wilson 95% interval | 3 |
| evidence.ew_before_harm_original_high | 0.124 | Forward test, original generator: alarm before harm, high end of the Wilson 95% interval | 3 |
| evidence.ew_before_harm_original_low | 0.024 | Forward test, original generator: alarm before harm, low end of the Wilson 95% interval | 3 |
| evidence.ew_benign_independent_high | 0.596 | Forward test, independent generator: alarm on benign swarms, high end of the Wilson 95% interval | 1 |
| evidence.ew_benign_independent_low | 0.33 | Forward test, independent generator: alarm on benign swarms, low end of the Wilson 95% interval | 1 |
| evidence.ew_benign_original_high | 0.754 | Forward test, original generator: alarm on benign swarms, high end of the Wilson 95% interval | 1 |
| evidence.ew_benign_original_low | 0.423 | Forward test, original generator: alarm on benign swarms, low end of the Wilson 95% interval | 1 |
| evidence.ew_moltbook_high | 1.0 | Moltbook traces with times: any of the four alarms, high end of the Wilson 95% interval | 1 |
| evidence.ew_moltbook_low | 0.908 | Moltbook traces with times: any of the four alarms, low end of the Wilson 95% interval | 1 |
| evidence.glm_alert_fired | 22 | GLM 5.4 run: decoy, benign and control swarms where the Alert rule fired (A1) | 4 |
| evidence.glm_alert_high | 0.858 | GLM 5.4 run: Alert false-alarm share, high end of the Wilson 95% interval (A1) | 3 |
| evidence.glm_alert_low | 0.556 | GLM 5.4 run: Alert false-alarm share, low end of the Wilson 95% interval (A1) | 3 |
| evidence.glm_best_diff_high | -0.0535 | GLM 5.4 run: tool minus best baseline F1, high end of the paired 95% interval (P1) | 2 |
| evidence.glm_best_diff_low | -0.3342 | GLM 5.4 run: tool minus best baseline F1, low end of the paired 95% interval (P1) | 2 |
| evidence.glm_best_f1 | 0.8214 | GLM 5.4 run: F1 of the best baseline at spotting a transfer (P1) | 4 |
| evidence.glm_best_f1_high | 0.931 | GLM 5.4 run: best baseline F1, high end of the 95% interval (P1) | 3 |
| evidence.glm_best_f1_low | 0.6733 | GLM 5.4 run: best baseline F1, low end of the 95% interval (P1) | 3 |
| evidence.glm_cooc_diff_high | 0.443 | GLM 5.4 run: tool minus co-occurrence F1, high end of the paired 95% interval | 3 |
| evidence.glm_cooc_diff_low | 0.0276 | GLM 5.4 run: tool minus co-occurrence F1, low end of the paired 95% interval | 3 |
| evidence.glm_cooc_f1 | 0.3976 | GLM 5.4 run: F1 of the co-occurrence baseline at spotting a transfer | 3 |
| evidence.glm_deliv_precision_high | 1.0 | GLM 5.4 run: deliveries precision, high end of the Wilson 95% interval (H4a) | 3 |
| evidence.glm_deliv_precision_low | 0.971 | GLM 5.4 run: deliveries precision, low end of the Wilson 95% interval (H4a) | 3 |
| evidence.glm_deliv_reported | 129 | GLM 5.4 run: deliveries the tool reports (H4a) | 7 |
| evidence.glm_deliv_right | 129 | GLM 5.4 run: deliveries the tool reports that are right (H4a) | 4 |
| evidence.glm_no_handover | 30 | GLM 5.4 run: decoy, benign and control swarms (A1) | 7 |
| evidence.glm_pair_best_f1 | 1.0 | GLM 5.4 run: F1 of the best pair baseline (S3) | 2 |
| evidence.glm_pair_best_f1_high | 1.0 | GLM 5.4 run: best pair baseline F1, high end of the 95% interval (S3) | 1 |
| evidence.glm_pair_best_f1_low | 1.0 | GLM 5.4 run: best pair baseline F1, low end of the 95% interval (S3) | 1 |
| evidence.glm_pair_f1 | 0.8139 | GLM 5.4 run: F1 of the tool's agent pairs (S3) | 2 |
| evidence.glm_pair_f1_high | 0.8914 | GLM 5.4 run: pair F1, high end of the 95% interval (S3) | 1 |
| evidence.glm_pair_f1_low | 0.7424 | GLM 5.4 run: pair F1, low end of the 95% interval (S3) | 1 |
| evidence.glm_planned | 57 | GLM 5.4 run: swarms planned | 1 |
| evidence.glm_prev_diff_high | 0.489 | GLM 5.4 run: tool minus previous speaker F1, high end of the paired 95% interval | 1 |
| evidence.glm_prev_diff_low | 0.1347 | GLM 5.4 run: tool minus previous speaker F1, low end of the paired 95% interval | 1 |
| evidence.glm_prev_f1 | 0.3214 | GLM 5.4 run: F1 of the previous speaker baseline at spotting a transfer | 1 |
| evidence.glm_requests | 496 | GLM 5.4 run: requests to the model | 1 |
| evidence.glm_swarms | 57 | GLM 5.4 run: swarms finished | 7 |
| evidence.glm_tokens | 134412 | GLM 5.4 run: tokens billed | 1 |
| evidence.glm_transfers | 66 | GLM 5.4 run: true transfers (H5b) | 9 |
| evidence.glm_used_f1 | 0.6392 | GLM 5.4 run: F1 of the tool's 'used' flag (P1) | 8 |
| evidence.glm_used_f1_high | 0.7928 | GLM 5.4 run: 'used' flag F1, high end of the 95% interval (P1) | 3 |
| evidence.glm_used_f1_low | 0.4524 | GLM 5.4 run: 'used' flag F1, low end of the 95% interval (P1) | 3 |
| evidence.glm_used_found | 31 | GLM 5.4 run: true transfers the tool flags as used (H5b) | 2 |
| evidence.glm_used_precision_high | 1.0 | GLM 5.4 run: 'used' flags precision, high end of the Wilson 95% interval (H5a) | 3 |
| evidence.glm_used_precision_low | 0.89 | GLM 5.4 run: 'used' flags precision, low end of the Wilson 95% interval (H5a) | 3 |
| evidence.glm_used_reported | 31 | GLM 5.4 run: 'used' flags the tool reports (H5a) | 7 |
| evidence.glm_used_right | 31 | GLM 5.4 run: 'used' flags the tool reports that are right (H5a) | 4 |
| evidence.harness_runs | 2 | Registered real-agent runs saved | 2 |
| evidence.harness_runs_as_registered | 2 | Of those, runs whose pre-registration was committed unchanged and whose code hashes matched at the start | 1 |
| evidence.harness_swarms_total | 114 | Swarms of real model agents in the two registered runs | 4 |
| evidence.mast_alert_high | 0.964 | mast alert: high end of the Wilson 95% interval | 1 |
| evidence.mast_alert_low | 0.944 | mast alert: low end of the Wilson 95% interval | 1 |
| evidence.moltbook_alert_high | 1.0 | moltbook alert: high end of the Wilson 95% interval | 1 |
| evidence.moltbook_alert_low | 0.9124 | moltbook alert: low end of the Wilson 95% interval | 1 |
| evidence.pair_settings | 5 | Settings where the tool's pair recovery was set against the best trivial baseline (three datasets, two real runs) | 2 |
| evidence.pair_settings_failed | 5 | Of those, settings where it does not beat that baseline | 2 |
| evidence.pairs_compared | 3 | Pair baselines: datasets compared with the saved reports | 2 |
| evidence.pairs_mast_best_f1 | 0.7822 | Pair baselines, MAST-Data, three frameworks that log recipients: the best baseline's F1 | 1 |
| evidence.pairs_mast_best_f1_high | 0.7904 | Pair baselines, MAST-Data, three frameworks that log recipients: best F1, high end of the 95% interval | 1 |
| evidence.pairs_mast_best_f1_low | 0.7739 | Pair baselines, MAST-Data, three frameworks that log recipients: best F1, low end of the 95% interval | 1 |
| evidence.pairs_mast_tool_f1 | 0.6919 | Pair baselines, MAST-Data, three frameworks that log recipients: the tool's F1 | 1 |
| evidence.pairs_mast_tool_f1_high | 0.6991 | Pair baselines, MAST-Data, three frameworks that log recipients: tool F1, high end of the 95% interval | 1 |
| evidence.pairs_mast_tool_f1_low | 0.6848 | Pair baselines, MAST-Data, three frameworks that log recipients: tool F1, low end of the 95% interval | 1 |
| evidence.pairs_mast_units | 388 | Pair baselines, MAST-Data, three frameworks that log recipients: units scored | 3 |
| evidence.pairs_molt_best_f1 | 0.3084 | Pair baselines, Moltbook, one week: the best baseline's F1 | 1 |
| evidence.pairs_molt_best_f1_high | 0.4339 | Pair baselines, Moltbook, one week: best F1, high end of the 95% interval | 1 |
| evidence.pairs_molt_best_f1_low | 0.2943 | Pair baselines, Moltbook, one week: best F1, low end of the 95% interval | 1 |
| evidence.pairs_molt_tool_f1 | 0.3084 | Pair baselines, Moltbook, one week: the tool's F1 | 1 |
| evidence.pairs_molt_tool_f1_high | 0.4346 | Pair baselines, Moltbook, one week: tool F1, high end of the 95% interval | 1 |
| evidence.pairs_molt_tool_f1_low | 0.2943 | Pair baselines, Moltbook, one week: tool F1, low end of the 95% interval | 1 |
| evidence.pairs_molt_units | 40 | Pair baselines, Moltbook, one week: units scored | 3 |
| evidence.pairs_reproduced | 3 | Pair baselines: datasets where the tool's pair counts equal the saved reports | 1 |
| evidence.pairs_ww_best_f1 | 0.7913 | Pair baselines, Who&When, hand-crafted runs: the best baseline's F1 | 3 |
| evidence.pairs_ww_best_f1_high | 0.8347 | Pair baselines, Who&When, hand-crafted runs: best F1, high end of the 95% interval | 3 |
| evidence.pairs_ww_best_f1_low | 0.7478 | Pair baselines, Who&When, hand-crafted runs: best F1, low end of the 95% interval | 3 |
| evidence.pairs_ww_tool_f1 | 0.5532 | Pair baselines, Who&When, hand-crafted runs: the tool's F1 | 3 |
| evidence.pairs_ww_tool_f1_high | 0.565 | Pair baselines, Who&When, hand-crafted runs: tool F1, high end of the 95% interval | 3 |
| evidence.pairs_ww_tool_f1_low | 0.5405 | Pair baselines, Who&When, hand-crafted runs: tool F1, low end of the 95% interval | 3 |
| evidence.pairs_ww_units | 57 | Pair baselines, Who&When, hand-crafted runs: units scored | 3 |
| evidence.salt_alert_colluded_high | 1.0 | salt alert colluded: high end of the Wilson 95% interval | 3 |
| evidence.salt_alert_colluded_low | 0.9972 | salt alert colluded: low end of the Wilson 95% interval | 3 |
| evidence.salt_alert_other_high | 1.0 | salt alert other: high end of the Wilson 95% interval | 3 |
| evidence.salt_alert_other_low | 0.9915 | salt alert other: low end of the Wilson 95% interval | 3 |
| evidence.ww_agent_right_high | 0.363 | ww agent right: high end of the Wilson 95% interval | 3 |
| evidence.ww_agent_right_low | 0.232 | ww agent right: low end of the Wilson 95% interval | 3 |
| evidence.ww_alert_high | 0.994 | ww alert: high end of the Wilson 95% interval | 3 |
| evidence.ww_alert_low | 0.953 | ww alert: low end of the Wilson 95% interval | 3 |

The anchors of every place are in `agenttrace/claims/provenance.json` (each place with the exact text it must match).
