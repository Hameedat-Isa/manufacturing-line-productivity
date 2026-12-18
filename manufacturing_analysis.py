from pathlib import Path
from datetime import time
from numbers import Real
import sys
import pandas as pd

# 1. Read input and output paths supplied in the terminal.
source = Path(sys.argv[1])
output = Path(sys.argv[2])
output.mkdir(parents=True, exist_ok=True)

# 2. Import the four worksheets. Downtime has an extra title row.
batches = pd.read_excel(source, sheet_name="Line productivity")
products = pd.read_excel(source, sheet_name="Products")
factors = pd.read_excel(source, sheet_name="Downtime factors")
wide = pd.read_excel(source, sheet_name="Line downtime", header=1)

# 3. Clean text and validate keys and missing values.
for table, columns in [(batches, ["Product", "Operator"]),
                       (products, ["Product", "Flavor", "Size"]),
                       (factors, ["Description", "Operator Error"])]:
    for col in columns:
        table[col] = table[col].str.strip().str.replace(r"[\x00-\x1f]", "", regex=True)
for table, key in [(batches, "Batch"), (products, "Product"),
                   (factors, "Factor"), (wide, "Batch")]:
    assert table[key].notna().all(), f"Missing {key}"
    assert table[key].is_unique, f"Duplicate {key}"
for table in [batches, products, factors]:
    assert not table.isna().any().any(), "Unexpected missing values"
assert set(batches["Product"]) <= set(products["Product"])
assert set(wide["Batch"]) == set(batches["Batch"])
assert set(map(int, wide.columns[1:])) == set(factors["Factor"])
assert set(factors["Operator Error"]) <= {"Yes", "No"}

# 4. Join production batches to their product standards.
batches = batches.merge(products, on="Product", how="left", validate="many_to_one")

# 5. Normalize times, including Excel's midnight-crossing cell.
def clean_time(value):
    if isinstance(value, time):
        return value
    if isinstance(value, Real):
        seconds = round((value % 1) * 86400) % 86400
        return time(seconds // 3600, seconds % 3600 // 60, seconds % 60)
    return pd.Timestamp(value).time()

def minutes(t):
    return t.hour * 60 + t.minute + t.second / 60

for col in ["Start Time", "End Time"]:
    batches[col] = batches[col].map(clean_time)
batches["Actual Production Time"] = (
    (batches["End Time"].map(minutes) - batches["Start Time"].map(minutes)) % 1440
).round().astype(int)
batches["Excess Production Time"] = batches["Actual Production Time"] - batches["Min batch time"]

# 6. Replace blank downtime with zero and unpivot the factor columns.
print("Blank downtime cells:", wide.iloc[:, 1:].isna().sum().sum())
wide = wide.fillna(0)
downtime = wide.melt(id_vars="Batch", var_name="Factor", value_name="Downtime Minutes")
downtime["Factor"] = downtime["Factor"].astype(int)
downtime["Downtime Minutes"] = pd.to_numeric(downtime["Downtime Minutes"]).astype(int)
assert downtime["Downtime Minutes"].ge(0).all()
downtime = downtime.merge(factors, on="Factor", how="left", validate="many_to_one")
assert len(downtime) == len(batches) * len(factors)
assert not downtime.duplicated(["Batch", "Factor"]).any()

# 7. Reconcile excess production time with downtime at batch level.
recorded = downtime.groupby("Batch")["Downtime Minutes"].sum().rename("Recorded")
check = batches[["Batch", "Excess Production Time"]].merge(recorded, on="Batch", validate="one_to_one")
check["Difference"] = check["Excess Production Time"] - check["Recorded"]
print("Batches with a downtime difference:", check["Difference"].ne(0).sum())
print(check.loc[check["Difference"].ne(0)].to_string(index=False))

# 8. Export the two cleaned model tables.
batches.to_csv(output / "Batches_clean.csv", index=False)
downtime.to_csv(output / "Downtime_clean.csv", index=False)

# 9. Print key results for cross-checking Power BI.
actual = batches["Actual Production Time"].sum()
standard = batches["Min batch time"].sum()
print("Total batches:", len(batches))
print("Downtime rows:", len(downtime))
print("Actual minutes:", actual)
print("Standard minutes:", standard)
print("Excess minutes:", actual - standard)
print("Production efficiency:", f"{standard / actual:.2%}")
print("Recorded downtime:", downtime["Downtime Minutes"].sum())
print("Downtime occurrences:", downtime["Downtime Minutes"].gt(0).sum())
print("Operator-related downtime:", downtime.loc[downtime["Operator Error"].eq("Yes"), "Downtime Minutes"].sum())
