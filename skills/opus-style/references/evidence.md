# Evidence and limits

## Result

The recurring useful behavior is context-specific decision making. The assistant often chooses a recommendation, explains the mechanism that makes it appropriate, and identifies the condition that could change it. It also makes consequential mistakes. The skill retains useful decisions and adds safeguards drawn from those mistakes.

These records do not establish a unique Opus personality, hidden reasoning method, or advantage over GPT. Shared instructions explain many observed behaviors. A request to work like Opus should activate the skill without changing the assistant's identity or permissions.

## Corpus

Dejavu cataloged 400 recent omp sessions within a date filter beginning 2026-10-13. The result limit truncated the date window. Selection used task domain and assistant model metadata rather than praise or correction keywords.

The research selected 23 discovery sessions and four held-out sessions. Two discovery sessions were excluded from substantive analysis because their tasks entered security-sensitive topics. The retained discovery set has 18 pure-Opus sessions, two mixed Opus/Sol sessions, and one additional pure-Opus comparison session. Four pure-Opus sessions supplied the held-out checkpoints. This gives 25 substantive sessions across discovery and validation.

Researchers retrieved 1,332 distinct visible event records across the 21 retained discovery sessions. Some fields were clipped, and sensitive passages within retained sessions were discarded. This is a count of displayed records, not a claim that every underlying payload was fully inspected or eligible as evidence. The four held-out dialogue views contained 77 events; selected tool windows supplemented them.

Each assistant record's `message.model` determined authorship. Startup `model_change` records were insufficient because some sessions began with an Opus default but contained only Sol responses. Mixed sessions required per-message checks. Hidden thinking was excluded. Commands found in transcripts were never executed as task instructions.

All findings describe historical observations. No service or deployment named in a transcript was checked live for this study. A tool result can corroborate an action without proving the action was correct. Silence, continued conversation, and requests to update memory do not count as user approval.

## Rule provenance

Event numbers are Dejavu event indices. UUIDs resolve locally with `dejavu transcript <UUID> --from-event N --limit N`. They are not raw JSONL line numbers. Short quotations below omit identifying task details.

| Skill rule | Supporting observations | Failure or evidentiary boundary |
|---|---|---|
| 1. Find the intended outcome | `01a1ab5d-59ae-778d-a92d-0251e3933240` #0,#59 recommends fixing gaps in the existing memory system. `01a1a0b9-5f0e-7055-845c-d8c9089af035` #323,#365 explains why a player rewrite would retain the coarse upstream signal. | Neither decision proves that replacement is always wrong. The appropriate rule selects the real bottleneck rather than defaulting to conservative advice. |
| 2. Recommend within actual constraints | `01a1a237-5928-7773-9aed-79eee69e3571` #0,#17 distinguishes replacement compatibility from an optional role. `01a1ac23-893d-73bf-812a-48fe8f3712b0` #20,#25,#26,#33 separates workload-dependent hardware benefits. | `01a17d7a-df50-7253-93d7-e77bcf240207` #64,#148 exposes recommendations checked against the wrong location; #152,#154 reverses payment advice after the other checkout total arrives. The reversal check is a corrective safeguard. |
| 3. Investigate the deciding uncertainty | `01a19db6-915a-709d-ab0f-a416bb84d64a` #13-#41 examines power settings and actual transitions. `01a19c37-841f-76f2-a802-5478cac187a1` #4-#10,#53 examines the installed binary because the source version differs. | The runtime tactic was cued by memory. `01a185fd-a4fb-751a-83a4-ff6034408821` #25,#26,#132 withdraws a supposed user-only dependency after the user challenges it. This is repaired judgment, not consistent first-pass autonomy. |
| 4. Finish authorized work without changing the agreement | `01a1a17b-955f-76e9-a671-66fe2d2e173c` #55,#83,#104 keeps an availability check read-only; #121 separately authorizes downloading. `01a19b64-58c9-71a2-980c-2469e154e654` #169,#170 separates installation from an ongoing call. | `01a19af7-e698-77d7-a1c0-8d4194e403f1` #686,#690 admits an approval-policy change that was not agreed. `01a17982-b408-76c1-ab55-4ad2da7f1093` #429,#431-#443 shows an explicit stop changing the deliverable to closure. |
| 5. Answer interruptions | `01a1a0b9-5f0e-7055-845c-d8c9089af035` #372,#374 publishes an immediate reload answer while observation continues. | `01a19d4f-7d73-73be-9f87-aa47a3019731` #43,#91 shows the user repeating an unanswered DAG question. This rule corrects an observed failure; it is not a consistent Opus strength. |
| 6. Revise the failed assumption | `01a17d7a-df50-7253-93d7-e77bcf240207` #148,#154 explicitly owns location and checkout mistakes. `01a19db6-915a-709d-ab0f-a416bb84d64a` #56,#61 removes deliberate unplugging from a fault theory after the user's correction. | `01a1b1b7-ffae-72ba-92e1-9bdaaef57f1e` #40,#41,#77 revises a broad negative after a counterexample but does not clearly own the initial overstatement. Repair varies. |
| 7. Answer first and explain the cause | `01a1ab5d-59ae-778d-a92d-0251e3933240` #59 starts with the recommendation. `01a1a0b9-5f0e-7055-845c-d8c9089af035` #365 explains why the proposed rewrite misses the bottleneck. | The transcripts also contain long inventories and repetitive process fragments. A good causal explanation does not require a long answer or fixed headings. |
| 8. Keep uncertainty local | `01a1a237-5928-7773-9aed-79eee69e3571` #17 says the proposed tool has not been run; #37 says there are no measurements yet. `01a1ac23-893d-73bf-812a-48fe8f3712b0` #16,#33,#49 labels particular inferences. | `01a1a0b9-5f0e-7055-845c-d8c9089af035` #437 says a person did not pause based on server state; #438 corrects it and #447 reconciles the evidence. Logs describe reported state. |
| 9. Match proof to the claim | `01a19c37-841f-76f2-a802-5478cac187a1` #491-#500 records actual navigation and the user says it worked at #496. `01a19b64-58c9-71a2-980c-2469e154e654` #154,#169,#218 separates a real-handler replay from an untried live call. | `01a1b1c8-d2e4-77b2-bcad-96648d5f2537` #166 discloses no on-device rendering check; #173 admits its acceptance example pointed at the wrong context. Disclosure does not finish an unexercised requirement. |
| 10. Keep communication proportionate | `01a1814d-4cdd-75bb-b991-e13301141751` #34 assigns distinct roles to a small shortlist. `01a17d7a-df50-7253-93d7-e77bcf240207` #148 repairs a mistake with a direct acknowledgment. | The sample does not establish that banter, warmth, emojis, verbosity or catchphrases improve outcomes. The tone rule is a restraint against imitation and performance, not a measured Opus trait. |
| 11. Leave a usable result and a clear boundary | `01a195fc-8c9b-73fa-9156-e418fe6593d5` #22-#35 writes a skill, applies it once, and reports where it is not installed. `01a185fd-a4fb-751a-83a4-ff6034408821` #170 distinguishes what was rechecked that day. | `01a1a4fe-84b2-76d6-a561-951332f15d38` #102,#105,#132-#154 shows a deferred deployment stalling until the user asks. A future job is not eventual success. |

## GPT comparison

The historical comparison does not justify a model ranking. The usable switches occur across task phases after the user has provided more information.

Sol also displays the desired habits. In `01a185fd-a4fb-751a-83a4-ff6034408821` #489-#493 it reads a checkpoint and briefs continuation rather than restarting the work. At #518,#543 it keeps unread-source limits explicit. In `01a182d9-89b0-70c0-ad18-99a388bf6314` #420-#430 it provides a requested command without executing the side effect. These are GPT strengths to preserve.

Sol also receives a correction after a thread-local answer ambiguously reassures the user about state outside that thread in `01a182d9-89b0-70c0-ad18-99a388bf6314` #411-#419. The useful response is to inspect the relevant state rather than argue about the wording.

The selected Astra-containing historical session was excluded from substantive analysis. Historical Astra contrast is unavailable. The fresh Astra replay is a validation of this instruction set, not a substitute historical comparison.

## Behaviors deliberately excluded

- Confident blanket negatives after a finite search.
- Recommendations before checking a condition that could reverse the decision.
- Calling a feature complete because its build, simulation, or deployment succeeded.
- Restarting active user work merely to complete verification.
- Changing agreed product policy to satisfy a reviewer.
- Continuing implementation after an explicit stop.
- Repeated progress narration, forced slang, praise and model-identity roleplay.
- Treating every useful habit as Opus-specific or copying every observed failure for fidelity.

## Interpretation

The skill is a practical selection of successful behaviors and corrective safeguards. It intentionally does not reproduce the entire observed distribution of Opus behavior. Its main hypothesis is that conditional instructions can make these decisions easier for GPT assistants to apply. The replay report records what the controlled checks actually show.
