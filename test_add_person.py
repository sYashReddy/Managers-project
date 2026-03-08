from utils.excel_handler import read_sheet, write_sheet
import pandas as pd

try:
    people = read_sheet("People")
    new_id = int(people["person_id"].max()) + 1 if len(people) else 1
    new_row = {"person_id": new_id, "name": "Test User", "role": "Tester", "email": "test@example.com"}
    people = pd.concat([people, pd.DataFrame([new_row])], ignore_index=True)
    write_sheet("People", people, user_email='test@example.com')
    print("Test write successful: added person id", new_id)
except Exception as e:
    print("Test write failed:", type(e).__name__, e)
