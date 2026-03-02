import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta

tickers = ["BTC-USD", "ETH-USD", "SOL-USD", "SPY", "QQQ", "TLT", "BIL", "GLD", "PAXG-USD"]
end_date = datetime.today()
start_date = end_date - timedelta(days=365*10)

print(f"Downloading 10-year data for: {tickers}")
data = yf.download(tickers, start=start_date, end=end_date)['Close']

# Forward fill to handle weekend/holiday gaps in some assets compared to others (like crypto vs stocks)
data.ffill(inplace=True)

# Save to CSV
data.to_csv("historical_data.csv")
print("Saved to historical_data.csv")
