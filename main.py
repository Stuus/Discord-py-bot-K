# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #
#                                                                   #
#   _   __  _    _   _____     ___    ____   _    _    _     ___    #
#  | | / / | |  | | |  __ \   / _ \  / ___\ | |  | |  | |   / _ \   #
#  | |/ /  | |  | | | |__| | / / \ \  \ \   | |__| |  | |  / / \ \  #
#  |   |   | |  | | | __  / / /  / /   \ \  |  __  |  | | / /  / /  #
#  | |\ \  | \__/ / | | \ \ \ \_/ /  ___\ \ | |  | |  | | \ \_/ /   #
#  |_| \_\  \____/  |_|  \_\ \___/   \____/ |_|  |_|  |_|  \___/    #
#                                                                   #
#                                                                   #
# # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # # #

import asyncio
import datetime
import discord
import dotenv
import io
import matplotlib
import os
import random
import sys
import traceback
import typing
import yaml

from discord.ext import commands
from dotenv import load_dotenv

from tools.color import Color as C
from tools.set import ConfigInfo, PureInfo





# = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = =
async def check_dependencies(c_list: list, cog_name: str):
    if not c_list:
        print(f"{C.red}Error: No cogs found for {cog_name}{C.reset}")
        return
    
    #Check if packaged
    if hasattr(sys, 'froze  n'):
        base_path = os.path.dirname(sys.executable)
    else:
        base_path = os.path.abspath(".")
    print(f"\n{"= "*50}\n{C.purple}[{cog_name}] checking dependencies...{C.reset}")
    all_passed = True
    for file_path in c_list:
        # If the file is packaged into an .exe, use sys._MEIPASS to get the base path
        full_path = os.path.join(base_path, file_path)
        
        if os.path.exists(full_path):
            print(f"{C.blue}Checker{C.reset} | [{C.green}OK{C.reset}]    found: {file_path}")
        else:
            print(f"{C.blue}Checker{C.reset} | [{C.yellow}ERROR{C.reset}] missing: {C.yellow}{file_path}{C.reset}")
            all_passed = False
            
    if not all_passed:
        print(f"{C.blue}Checker{C.reset} | [{C.yellow}WARNING{C.reset}] {cog_name} is missing dependencies. might cause runtime errors.")
    
    print(f"{C.purple}[{cog_name}] dependency check completed.{C.reset}\n{"= "*50}\n")

class CogRead:
    @classmethod
    def get_cogs(cls):
        cogs = []
        try:
            # If the file package to `.exe` , than sys._MEIPASS
            base_path = sys._MEIPASS
        except AttributeError:
            base_path = os.path.abspath(".")

        cogs_path = os.path.join(base_path, "Cogs")

        if os.path.exists(cogs_path):
            for Filename in os.listdir(cogs_path):
                if Filename.startswith('cog') and Filename.endswith('.py'):
                    add = str(f'Cogs.{Filename[:-3]}')
                    cogs.append(add)
        else:
            print(f"{C.red}Error: Cogs folder not found at {cogs_path}{C.reset}")
        return cogs

# = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = =

class Client(commands.AutoShardedBot):
    def __init__(self, **kwargs):
        super().__init__(
            intents=discord.Intents().all(),
            **kwargs
            )
        self.cogslist = CogRead.get_cogs()

    async def on_ready(self):
        dt = str(datetime.datetime.now())[:-7]
        print(f'                    {C.lightblue}Bot Version: {PureInfo.self_version}{C.reset}')
        # TODO: 檢查 github 上的最新發布，如果有新版本則 DM bot_owner
        
        # get shard info of this process
        shards_info = list(self.shards.keys()) if self.shards else "Auto"
        print(f'{dt}{C.green} Logged with :  {self.user.name}{C.reset} Shards : {shards_info} (Total: {self.shard_count}){C.reset}')
        synced = await self.tree.sync()
        command_names = [command.name for command in synced]
        print(f'{C.blue}                    Application commands Synced  {str(len(synced))}   Commands')
        print(f'                    {command_names}{C.reset}')

    async def setup_hook(self):
        for ext in self.cogslist:
            await self.load_extension(ext)
            module = sys.modules.get(ext)
            if hasattr(module, '__dependencies__'):
                await check_dependencies(module.__dependencies__, ext)


# = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = = =

if __name__ == "__main__":
    try:
        if getattr(sys, 'frozen', False):
            exe_env_path = os.path.join(os.path.dirname(sys.executable), ".env")
            if os.path.exists(exe_env_path):
                load_dotenv(dotenv_path=exe_env_path)
            else:
                load_dotenv()
        else:
            load_dotenv()
        env_token = os.getenv(f"{ConfigInfo.bot_name}_TOKEN")
        
        shard_kwargs: dict[str, typing.Any] = {}
        # If .env file has SHARD_ID, it will enable manual sharding and lock a single Shard
        if (shard_id_env := os.getenv("SHARD_ID")) is not None:
            ids = [shard_id_env]
            shard_kwargs['shard_ids'] = [int(i) for i in ids]
            # Read the total number of shards (default to 3 to prevent errors)
            shard_kwargs['shard_count'] = int(os.getenv("SHARD_COUNT", "3"))

        # if kwargs is empty, AutoShardedBot will automatically start and take over all shards
        client = Client(command_prefix=ConfigInfo.command_prefix,**shard_kwargs)

        if env_token is None:
            raise ValueError(f"Missing environment variable: {ConfigInfo.bot_name}_TOKEN")

        client.run(token=env_token)
    except Exception as e:
        print(f"{C.red}Error while running bot process: {e}{C.reset}")
        traceback.print_exc()
    finally:
        dt = str(datetime.datetime.now())[:-7]
        print(f'{dt} {C.yellow}Bot Shutdown.{C.reset}')
        sys.exit(0)