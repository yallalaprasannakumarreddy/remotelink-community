# Publish this copy to GitHub

This guide publishes **this cleaned copy only**. Leave the recovery/source bundle untouched. Do not upload `RemoteLink-1.1.6-source-project-tested.zip` or the folder that contains the APK and decompiled reference.

## Before creating a public repository

1. Review `LICENSE-STATUS.md` and `THIRD_PARTY_NOTICES.md`. The MIT license is included for the RemoteLink project code; third-party dependencies keep their upstream licenses.
2. Review the complete staged files and make sure there are no personal configs, credentials, pairing data, tunnel URLs, keys, logs, or APKs.
3. Decide whether you want the repository public. A private GitHub repo is a safer place for an initial review, but private visibility does not settle ownership or license rights.

## Create and push the repository

Create a new empty repository on GitHub. Do not select GitHub's “add a README” option because this copy already contains one. Then open PowerShell in this folder and run:

```powershell
git init
git add .
git status --short
git diff --cached --stat
git diff --cached
git commit -m "Prepare RemoteLink community project"
git branch -M main
git remote add origin https://github.com/OWNER/REPOSITORY.git
git push -u origin main
```

Replace `OWNER` and `REPOSITORY` with the values for the repository you created. Review the staged diff before committing. If any secret was committed, deleting it in a later commit does not erase it from Git history; rotate the credential and rewrite history before sharing.

When you later change the project, use a branch and pull request so changes can be reviewed before they land on `main`.

