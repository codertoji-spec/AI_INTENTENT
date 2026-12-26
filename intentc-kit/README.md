# intentc kit

Everything you need to build intentc (the Intent Compiler) with an AI coding agent.

## How to use
1. Read PROJECT_OVERVIEW.md once.
2. Open Claude Code in an empty folder.
3. Paste prompts/00_MAIN_PROMPT.md. Let the agent confirm its understanding.
4. Paste prompts/01_M1_skeleton.md. Review, test, commit.
5. Repeat for each milestone prompt, in order. Never paste two at once.
6. Copy examples/ into the new repo as tests/fixtures/kit_examples/ before M2.

## Rules for you
- Run the tests yourself after every milestone.
- Commit after every milestone (git tag m1, m2, ...).
- Keep notes.md: what broke, what you decided.
- If the agent says something conflicts with how Claude Code actually works,
  believe the current docs, not the prompt.
