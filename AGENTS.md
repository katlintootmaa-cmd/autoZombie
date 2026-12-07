# AutoZombie development instructions

- Before making changes, read the project overview and the hunt workflow. [README](README.md) · [MyStyle](MY_STYLE.md)
- Update the development log after every substantial development step, decision or check, including when the user does not explicitly request it. Under the date in Estonia (`YYYY-MM-DD`), record the work, affected files or functions, and the actual results of checks. Note significant unfinished work and blockers. Add work to the existing section for that day and keep earlier entries. [Development log](development/log.md)
- In the log, distinguish automated tests, checks on recorded game screenshots and live-game trials.
- Write a longer blog post when a development milestone forms a complete story. Explain the problem, the chosen solution and the outcome. Add the post to the blog index. [Development blog](development/blog/README.md)

## GitHub workflow

- Use a short issue title that names the change directly. When the work is complete, summarize what changed and how it was verified. Avoid role-based user-story titles.
- After confirming that the squash commit is on the remote default branch, automatically close the linked issue if it is still open (`gh issue close <number>`). Include the squash commit in the closing comment.
- Automatically delete the merged feature branch locally (`git branch -D <branch>`) and on `origin` wherever it exists (`git push origin --delete <branch>`). Before deletion, verify that the branch contains only the work included in the merge and that no worktree has it checked out. The maintainer has authorized the issue closure and branch cleanup in advance, so do them without asking.
