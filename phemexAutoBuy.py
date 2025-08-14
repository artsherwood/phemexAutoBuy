import os 
import sys
import time
import json
import math

dir_path = os.path.dirname(os.path.realpath(__file__))
sys.path.append(dir_path + "/../")

with open('local.settings.json') as json_data:
  appSettings = json.load(json_data)

TODOIST_APITOKEN = appSettings["todoist"]["apiToken"]
TODOIST_PROJECTNAME = appSettings["todoist"]["project"]
TODOIST_INBOX = appSettings["todoist"]["inbox"]
TODOIST_OUTBOX = appSettings["todoist"]["outbox"]

PHEMEX_API_ID = appSettings["phemex"]["apiId"]
PHEMEX_API_SECRET = appSettings["phemex"]["apiSecret"]
BUY_ON_GOLD_STAR = appSettings["rules"]["buyOnGoldStarAlert"] == True
BUY_ON_TEST = appSettings["rules"]["buyOnTestAlert"] == True

from phemex.client import Client
from phemex.exceptions import PhemexAPIException
from functools import reduce
from decimal import Decimal
from datetime import datetime, timezone
from todoist_api_python.api import TodoistAPI

class PhemexAgent:
    def tryOpenLongPosition(self, leverage, stopLoss):
        # Create the phemex api client
        client = Client(PHEMEX_API_ID, PHEMEX_API_SECRET, False)

        # Get account and positions
        r = client.query_account_positions(Client.CURRENCY_USDT,Client.SYMBOL_BTCUSDT)
        #print(r)

        openPositions = list(filter(lambda x: x["size"] != "0", r["data"]["positions"]))
        if len(openPositions) > 0:
            print("!! Already in a position. Order will NOT be placed.")
            return False

        # Place a new order, priceEp is scaled price, check our API doc for more info about scaling
        # https://github.com/phemex/phemex-api-docs/blob/master/Public-API-en.md#scalingfactors
        try:
            availableBalance = float(r["data"]["account"]["accountBalanceRv"]) - float(r["data"]["account"]["totalUsedBalanceRv"])
            print(f"Available balance={availableBalance}")

            # Get current market price
            print(f"Getting market price for {Client.SYMBOL_BTCUSD}...")
            r = client.query_recent_trades(Client.SYMBOL_BTCUSD)
            trades = r["result"]["trades"]
            prices = [x[2] for x in trades]
            currentPrice = reduce(lambda x, y: x + y, prices) / len(prices) / 10000
            print(f"current BTC price={currentPrice}")

            orderQuantity = math.floor(Decimal(availableBalance * leverage / currentPrice)*9500)/10000
            print(f"orderQuantity={orderQuantity}")

            print(f"Setting leverage to {leverage}X...")
            # Set the leverage
            r = client.change_leverage(Client.SYMBOL_BTCUSDT, leverage, leverage)
            #print(r)

            print("Placing BUY order...")
            rq = {
                "symbol":Client.SYMBOL_BTCUSDT, 
                "clOrdID":SUBSCRIPTION_NAME + "Test1" + str(time.time()), 
                "side":Client.SIDE_BUY, 
                "posSide":Client.POSSIDE_LONG,
                "orderQtyRq":orderQuantity, 
                "ordType":Client.ORDER_TYPE_MARKET,
                "stopLossRp": stopLoss,
                "slTrigger": "ByMarkPrice",
                "timeInForce" : Client.TIF_GOOD_TILL_CANCEL}
            #print("request:" + str(rq))
            r = client.place_order(rq)
            #print("response:" + str(r))
            ordid = r["data"]["orderID"]
            print(f"BUY order placed: OrderId = {ordid}")

            return True
        except PhemexAPIException as e:
            print(e)
            return  False

def get_first(iterable, default=None):
  if iterable:
    for item in iterable:
      return item
  return default

def log(message):
    formatted_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(message)

def lognb(message):
    formatted_date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(message, end="", flush=True)

api = TodoistAPI(TODOIST_APITOKEN)
projects = next(api.get_projects())
project = get_first(project for project in projects if project.name == TODOIST_PROJECTNAME)
projectId = project.id if project is not None else None
if not projectId:
    sys.exit(f"Project named {TODOIST_PROJECTNAME} not found")

sections = next(api.get_sections(projectId))
section = get_first(section for section in sections if section.name == TODOIST_INBOX)
inboxId = section.id if section is not None else None
if not inboxId:
    sys.exit(f"Inbox Section named {TODOIST_INBOX} not found in project {TODOIST_PROJECTNAME}")

if f"{TODOIST_OUTBOX}" != "":
    sections = next(api.get_sections(projectId))
    section = get_first(section for section in sections if section.name == TODOIST_OUTBOX)
    outboxId = section.id if section is not None else None
    if not outboxId:
        sys.exit(f"Outbox Section named {TODOIST_OUTBOX} not found in project {TODOIST_PROJECTNAME}")

lognb("Waiting for alerts...")

while True:
    tasks = next(api.get_tasks(project_id=projectId, section_id=inboxId))
    task = get_first(task for task in tasks)
    taskId = task.id if task is not None else None

    if not taskId:
        time.sleep(30)
        print(".", end="", flush=True)
        continue

    print("")
    print("")

    minutesAgo = (datetime.now(timezone.utc) - task.updated_at).total_seconds() / 60
    if minutesAgo < 10:
        try:
            jsonContent = json.loads(task.content)
        except Exception as e:
            jsonContent = None

        if jsonContent:
            alertType = jsonContent["Alert"]
            leverage = jsonContent["SuggestedLeverage"]
            stopLoss = jsonContent["SuggestedStopLoss"]
            placeAutomaticBuy = jsonContent["PlaceAutomaticBuy"] == True
            isGoldStarAlert = alertType == "Gold Star Alert"
            isTestAlert = not isGoldStarAlert

            if isGoldStarAlert:
                log(f"Gold Star Alert Received! Leverage={leverage}X, SL={stopLoss}, Buy={placeAutomaticBuy}")
            else:
                log(f"Test Alert Received! Leverage={leverage}X, SL={stopLoss}, Buy={placeAutomaticBuy}")

            if not placeAutomaticBuy:
                log(f"Buy=False. Order will NOT be placed.")
            else:
                if isGoldStarAlert:
                    if BUY_ON_GOLD_STAR:
                        phemexAgent = PhemexAgent()
                        phemexAgent.tryOpenLongPosition(leverage, stopLoss)
                    else:
                        log(f"BUY_ON_GOLD_STAR is False. Order will NOT be placed.")
                    continue
                if BUY_ON_TEST:
                    phemexAgent = PhemexAgent()
                    phemexAgent.tryOpenLongPosition(leverage, stopLoss)
                else:
                    log(f"BUY_ON_TEST is False. Order will NOT be placed.")
        else:
            log("Alert message was not in valid JSON format. Will not be processed.")
    else:
       log("Alert is over 10 minutes old. Will not be processed.")

    if outboxId:
        api.move_task(task.id, section_id=outboxId)
    else:
        api.delete_task(task.id)

    print("")
    lognb("Waiting for alerts...")

