# ReelScope: Netflix Movie Intelligence

A Streamlit app that turns a catalogue CSV into rankings, search, analytics and charts.

## Run it in VS Code

1. Install Python 3.10 or newer (on Windows, tick "Add Python to PATH") and VS Code with the Python extension.
2. Unzip the project. In VS Code choose **File > Open Folder** and pick the `reelscope` folder.
3. Open a terminal with **Terminal > New Terminal**.
4. Create a virtual environment:

   ```
   python -m venv .venv
   ```

5. Activate it.

   Windows PowerShell:
   ```
   .venv\Scripts\Activate.ps1
   ```
   If PowerShell blocks the script, run this once in that terminal and try again:
   ```
   Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
   ```
   macOS or Linux (use `python3` in step 4):
   ```
   source .venv/bin/activate
   ```

6. Install the libraries and start the app:

   ```
   pip install -r requirements.txt
   streamlit run app.py
   ```

7. The browser opens at http://localhost:8501. Press `Ctrl+C` in the terminal to stop.

## Files

| File | Purpose |
|---|---|
| `app.py` | The whole application |
| `requirements.txt` | Libraries to install |
| `.streamlit/config.toml` | Dark theme (keep it in this folder) |
| `netflix_data.csv` | Your dataset, loaded automatically |

## Pages

- **Overview**: KPI cards and automatic insights
- **Rankings**: 10 longest and 10 shortest movies
- **Search**: partial title search with movie cards
- **Analytics**: genres, countries, release years
- **Compare**: longest and shortest side by side
- **Data studio**: column detection, cleaning report, download

## How the data is treated

- Exact duplicate rows are removed after spacing and spelling are tidied.
- Known variants are unified (for example `USA` and `U.S.A` become `United States`).
  Edit `COUNTRY_FIXES` in `app.py` to add more.
- Missing text shows as `Unknown`. Missing numbers stay blank.
- A `minutes` column is added, taken from `duration`.
- Movie rankings use rows of type Movie that have a runtime. Ties go to the newest release, then title A to Z.
- Ratings are shown exactly as the file gives them. The app does not verify them.

## Limits of the current dataset

- Movie runtimes are only 110 or 125 minutes, so the top and bottom 10 are slices of large ties.
- Some rows labelled TV Show list a movie runtime. Data studio lists them.
- The file includes platforms other than Netflix. Use the "Netflix listings only" filter if needed.
