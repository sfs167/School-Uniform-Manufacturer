# Streamlit Cloud deployment

This app runs the optimizer locally in Streamlit with Pyomo and HiGHS. It does not use Nextmv credentials.

## Streamlit Cloud settings

- Main file path: `streamlit_no_nextmv/streamlit_app.py`
- Requirements file: `streamlit_no_nextmv/requirements.txt`
- Secrets: none

## Included input

The default workbook is bundled in this folder:

- `streamlit_no_nextmv/new2_clean_data_20_clients.xlsx`

Users can also upload another `.xlsx` file from the app sidebar.

## Model source

The Streamlit app imports model functions from:

- `nextmv_test/main.py`

Keep `nextmv_test/main.py` in the same repository when deploying.
