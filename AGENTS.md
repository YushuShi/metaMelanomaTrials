# metaMelanomaTrials public repository

Run the saved website with `python app.py`. Preserve numerical results, cohort
identity, treatment direction and provenance. Saved JSON gzip files are release
artifacts. Include changed artifacts and their producing code together.

Never commit credentials, private request/response archives, downloaded articles,
accounting databases or local backups. The public application reviews a saved
snapshot. Cloning it does not authorize paid model requests or new screening.
Use the December V3 core in `metamelanoma.r2_v3` for R2 eligibility and quantitative
extraction. Preserve reported drug names, counts, outcome estimates, units,
comparisons and source passages. Track screening and extraction separately.
Do not rescreen excluded articles when filling extraction gaps.

The canonical pipeline is `src/metamelanoma`. Historical versions stay in the
owner's local archive. Keep tests focused on changed behavior.
