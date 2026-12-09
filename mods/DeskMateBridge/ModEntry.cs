using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Xna.Framework;
using StardewModdingAPI;
using StardewModdingAPI.Events;
using StardewValley;
using StardewValley.Menus;
using StardewValley.Pathfinding;
using StardewValley.TerrainFeatures;
using StardewValley.Tools;
using SObject = StardewValley.Object;

namespace DeskMateBridge
{
    public class ModEntry : Mod
    {
        private HttpListener? _listener;
        private CancellationTokenSource? _cts;
        private readonly ConcurrentQueue<Action> _mainThreadQueue = new();
        private readonly ConcurrentQueue<object> _eventQueue = new();

        private string? _activeTaskType; // "clear"|"water"|"harvest"|"hoe"|"plant"|"pet"|"goto"|"buy_seeds"
        private string _activeTarget = "all";
        private int _remainingCount = 0;
        private int _doneCount = 0;
        private Point? _currentTargetTile;
        private string? _currentTargetKind;
        private long _currentAnimalId = 0;
        private int _swingCountOnCurrent = 0;
        private int _actionCooldownTicks = 0;
        private int _pathTimeoutTicks = 0;
        private string _lastStatus = "idle";

        // 跨地图寻路 & 买种子状态
        private string _navDestMap = "";
        private string _buySeedName = "";
        private int _buySeedCount = 5;
        private int _warpWaitTicks = 0;
        private int _navRetryCount = 0;

        // NPC 对话窃听状态
        private string _lastDialogueKey = "";
        private string _lastDialogueSpeaker = "";
        private string _lastDialogueText = "";
        private int _dialogueCooldownTicks = 0;

        public override void Entry(IModHelper helper)
        {
            helper.Events.GameLoop.UpdateTicked += OnUpdateTicked;
            helper.Events.GameLoop.ReturnedToTitle += (_, _) => StopTask("returned_to_title");
            StartHttpServer();
            Monitor.Log("DeskMateBridge v1.2 已启动: http://127.0.0.1:8765/", LogLevel.Info);
        }

        private void StartHttpServer()
        {
            _cts = new CancellationTokenSource();
            _listener = new HttpListener();
            _listener.Prefixes.Add("http://127.0.0.1:8765/");
            try
            {
                _listener.Start();
                Task.Run(() => ListenLoop(_cts.Token));
            }
            catch (Exception ex) { Monitor.Log($"HTTP 启动失败: {ex.Message}", LogLevel.Error); }
        }

        private async Task ListenLoop(CancellationToken token)
        {
            while (!token.IsCancellationRequested && _listener != null && _listener.IsListening)
            {
                try
                {
                    var ctx = await _listener.GetContextAsync();
                    _ = Task.Run(() => HandleRequest(ctx), token);
                }
                catch { break; }
            }
        }

        private int ParseInt(string body, string key, int def, int max = 30)
        {
            if (string.IsNullOrWhiteSpace(body)) return def;
            try
            {
                using var doc = JsonDocument.Parse(body);
                if (doc.RootElement.TryGetProperty(key, out var c)) return Math.Clamp(c.GetInt32(), 1, max);
            }
            catch { }
            return def;
        }

        private string ParseStr(string body, string key, string def)
        {
            if (string.IsNullOrWhiteSpace(body)) return def;
            try
            {
                using var doc = JsonDocument.Parse(body);
                if (doc.RootElement.TryGetProperty(key, out var t)) return t.GetString() ?? def;
            }
            catch { }
            return def;
        }

        private void HandleRequest(HttpListenerContext ctx)
        {
            string path = ctx.Request.Url?.AbsolutePath?.TrimEnd('/') ?? "";
            string body = "";
            if (ctx.Request.HasEntityBody)
            {
                using var reader = new StreamReader(ctx.Request.InputStream, Encoding.UTF8);
                body = reader.ReadToEnd();
            }

            var tcs = new TaskCompletionSource<object>();
            _mainThreadQueue.Enqueue(() =>
            {
                try
                {
                    if (path == "/events")
                    {
                        var list = new List<object>();
                        while (_eventQueue.TryDequeue(out var ev)) list.Add(ev);
                        tcs.SetResult(new { ok = true, events = list });
                        return;
                    }
                    if (!Context.IsWorldReady)
                    {
                        tcs.SetResult(new { ok = false, error = "游戏尚未进入存档世界" });
                        return;
                    }

                    if (path == "/state") tcs.SetResult(BuildState());
                    else if (path == "/action/clear")
                    {
                        string target = ParseStr(body, "target", "all");
                        int count = ParseInt(body, "count", 5, 30);
                        StartTask("clear", target, count);
                        tcs.SetResult(new { ok = true, message = $"已启动清理/采集任务: target={target}, count={count}" });
                    }
                    else if (path == "/action/water")
                    {
                        int count = ParseInt(body, "count", 10, 40);
                        StartTask("water", "crops", count);
                        tcs.SetResult(new { ok = true, message = $"已启动自动浇水: {count} 格" });
                    }
                    else if (path == "/action/harvest")
                    {
                        int count = ParseInt(body, "count", 15, 50);
                        StartTask("harvest", "crops", count);
                        tcs.SetResult(new { ok = true, message = $"已启动自动收菜: {count} 株" });
                    }
                    else if (path == "/action/hoe")
                    {
                        int count = ParseInt(body, "count", 6, 20);
                        StartTask("hoe", "soil", count);
                        tcs.SetResult(new { ok = true, message = $"已启动自动锄地: {count} 格" });
                    }
                    else if (path == "/action/plant")
                    {
                        int count = ParseInt(body, "count", 10, 30);
                        StartTask("plant", "seeds", count);
                        tcs.SetResult(new { ok = true, message = $"已启动自动播种: {count} 格" });
                    }
                    else if (path == "/action/pet")
                    {
                        int count = ParseInt(body, "count", 10, 30);
                        StartTask("pet", "animals", count);
                        tcs.SetResult(new { ok = true, message = $"已启动自动摸动物: {count} 只" });
                    }
                    else if (path == "/action/goto")
                    {
                        string dest = MapAlias(ParseStr(body, "destination", "Town"));
                        StopTask("replaced");
                        _activeTaskType = "goto";
                        _navDestMap = dest;
                        _navRetryCount = 0;
                        _lastStatus = "navigating";
                        Game1.addHUDMessage(new HUDMessage($"桌灵开始自动寻路前往: {dest}", 2));
                        tcs.SetResult(new { ok = true, message = $"已启动跨地图自动寻路，目的地: {dest}" });
                    }
                    else if (path == "/action/buy_seeds")
                    {
                        if (Game1.timeOfDay < 900 || Game1.timeOfDay >= 1700)
                        {
                            tcs.SetResult(new { ok = false, error = $"现在是 {Game1.timeOfDay}，皮埃尔杂货店营业时间是 9:00-17:00，目前打烊啦！" });
                            return;
                        }
                        string seed = ParseStr(body, "seed_name", "auto");
                        int count = ParseInt(body, "count", 5, 50);
                        StopTask("replaced");
                        _activeTaskType = "buy_seeds";
                        _navDestMap = "SeedShop";
                        _buySeedName = seed;
                        _buySeedCount = count;
                        _navRetryCount = 0;
                        _lastStatus = "buying_seeds";
                        Game1.addHUDMessage(new HUDMessage($"桌灵出发去皮埃尔商店买 {count} 包种子啦！", 2));
                        tcs.SetResult(new { ok = true, message = $"已自动寻路前往皮埃尔杂货店，到达后将购买 {count} 包种子（{seed}）" });
                    }
                    else if (path == "/action/stop")
                    {
                        StopTask("stopped_by_user");
                        tcs.SetResult(new { ok = true, message = "已急停，控制权已交还玩家" });
                    }
                    else tcs.SetResult(new { ok = false, error = $"未知接口: {path}" });
                }
                catch (Exception ex) { tcs.SetResult(new { ok = false, error = ex.Message }); }
            });

            object result = tcs.Task.Wait(3000) ? tcs.Task.Result : new { ok = false, error = "游戏主线程超时" };
            byte[] buf = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(result));
            ctx.Response.ContentType = "application/json; charset=utf-8";
            ctx.Response.ContentLength64 = buf.Length;
            ctx.Response.OutputStream.Write(buf, 0, buf.Length);
            ctx.Response.Close();
        }

        private static string MapAlias(string raw)
        {
            string s = (raw ?? "").Trim().ToLower();
            if (s.Contains("seed") || s.Contains("皮埃尔") || s.Contains("商店") || s.Contains("杂货")) return "SeedShop";
            if (s.Contains("house") || s.Contains("农舍") || s.Contains("回家") || s.Contains("家")) return "FarmHouse";
            if (s.Contains("farm") || s.Contains("农场")) return "Farm";
            if (s.Contains("town") || s.Contains("小镇") || s.Contains("镇")) return "Town";
            if (s.Contains("beach") || s.Contains("海滩") || s.Contains("海边")) return "Beach";
            if (s.Contains("mountain") || s.Contains("矿") || s.Contains("山")) return "Mountain";
            if (s.Contains("forest") || s.Contains("森林")) return "Forest";
            return raw;
        }

        private object BuildState()
        {
            var p = Game1.player;
            var loc = Game1.currentLocation;
            Point pt = p.TilePoint;

            int weeds = 0, twigs = 0, stones = 0, forage = 0, trees = 0, dryCrops = 0, ripeCrops = 0, emptySoil = 0;
            foreach (var pair in loc.Objects.Pairs)
            {
                if (Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y)) > 18f) continue;
                var o = pair.Value;
                if (o.Name.Contains("Weed", StringComparison.OrdinalIgnoreCase)) weeds++;
                else if (o.Name.Equals("Twig", StringComparison.OrdinalIgnoreCase)) twigs++;
                else if (o.Name.Equals("Stone", StringComparison.OrdinalIgnoreCase)) stones++;
                else if (o.IsSpawnedObject) forage++;
            }
            foreach (var pair in loc.terrainFeatures.Pairs)
            {
                if (Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y)) > 18f) continue;
                if (pair.Value is HoeDirt dirt)
                {
                    if (dirt.crop == null) emptySoil++;
                    else
                    {
                        if (!dirt.crop.dead.Value && dirt.state.Value == HoeDirt.dry) dryCrops++;
                        if (dirt.readyForHarvest()) ripeCrops++;
                    }
                }
                else if (pair.Value is Tree tr && tr.growthStage.Value >= 5) trees++;
            }

            var animals = GetLocationAnimals(loc).ToList();
            return new
            {
                ok = true,
                location = loc.Name,
                season = Game1.currentSeason,
                tile = new { x = pt.X, y = pt.Y },
                stamina = (int)p.Stamina,
                max_stamina = p.MaxStamina,
                money = p.Money,
                time = Game1.timeOfDay,
                holding = p.CurrentTool?.Name ?? p.ActiveObject?.Name ?? "空手",
                nearby = new { weeds, twigs, stones, forage, trees, dry_crops = dryCrops, ripe_crops = ripeCrops, empty_soil = emptySoil, animals = animals.Count },
                last_npc_dialogue = string.IsNullOrEmpty(_lastDialogueSpeaker) ? null : new { speaker = _lastDialogueSpeaker, text = _lastDialogueText },
                task = new { active = _activeTaskType != null, type = _activeTaskType, dest = _navDestMap, done = _doneCount, remaining = _remainingCount, status = _lastStatus }
            };
        }

        private void StartTask(string taskType, string target, int count)
        {
            StopTask("replaced");
            _activeTaskType = taskType;
            _activeTarget = target;
            _remainingCount = count;
            _doneCount = 0;
            _lastStatus = "running";
            string label = taskType switch
            {
                "water" => "自动浇水", "harvest" => "自动收菜", "hoe" => "自动锄地",
                "plant" => "自动播种", "pet" => "摸摸小动物",
                _ => target == "trees" ? "自动砍树" : "清理采集"
            };
            Game1.addHUDMessage(new HUDMessage($"桌灵开始执行: {label} ({count}个)", 2));
        }

        private void StopTask(string reason)
        {
            _activeTaskType = null;
            _currentTargetTile = null;
            _currentTargetKind = null;
            _currentAnimalId = 0;
            _swingCountOnCurrent = 0;
            _remainingCount = 0;
            _navDestMap = "";
            _lastStatus = reason;
            if (Context.IsWorldReady && Game1.player != null)
                Game1.player.controller = null;
        }

        private void PollNpcDialogue()
        {
            if (_dialogueCooldownTicks > 0) _dialogueCooldownTicks--;
            if (!Context.IsWorldReady) return;
            if (Game1.activeClickableMenu is DialogueBox db && db.characterDialogue?.speaker != null)
            {
                string speaker = db.characterDialogue.speaker.displayName ?? db.characterDialogue.speaker.Name ?? "";
                string text = (db.getCurrentString() ?? "").Trim();
                if (!string.IsNullOrWhiteSpace(speaker) && text.Length >= 4)
                {
                    _lastDialogueSpeaker = speaker;
                    _lastDialogueText = text;
                    string key = $"{speaker}:{text}";
                    if (key != _lastDialogueKey && _dialogueCooldownTicks == 0)
                    {
                        _lastDialogueKey = key;
                        _dialogueCooldownTicks = 900;
                        while (_eventQueue.Count > 3) _eventQueue.TryDequeue(out _);
                        _eventQueue.Enqueue(new { event_type = "npc_dialogue", speaker, text, location = Game1.currentLocation?.Name ?? "" });
                    }
                }
            }
        }

        private void OnUpdateTicked(object? sender, UpdateTickedEventArgs e)
        {
            while (_mainThreadQueue.TryDequeue(out var act)) act();
            PollNpcDialogue();

            if (!Context.IsWorldReady || _activeTaskType == null) return;
            if (Game1.activeClickableMenu != null) return;
            if (_warpWaitTicks > 0) { _warpWaitTicks--; return; }

            var p = Game1.player;
            if (_activeTaskType is "goto" or "buy_seeds")
            {
                TickCrossMapNavigation();
                return;
            }

            if (p.Stamina <= 10 && _activeTaskType is "clear" or "water" or "hoe" && _activeTarget != "weeds" && _activeTarget != "forage")
            {
                Game1.addHUDMessage(new HUDMessage("体力快见底啦，桌灵已暂停干活！", 3));
                StopTask("low_stamina");
                return;
            }

            if (_actionCooldownTicks > 0) { _actionCooldownTicks--; return; }
            if (p.UsingTool) return;

            if (p.controller != null)
            {
                _pathTimeoutTicks++;
                if (_pathTimeoutTicks > 300) { p.controller = null; _currentTargetTile = null; }
                return;
            }

            if (_currentTargetTile.HasValue)
            {
                Point target = _currentTargetTile.Value;
                Point pt = p.TilePoint;
                if (Math.Abs(target.X - pt.X) + Math.Abs(target.Y - pt.Y) <= 1)
                {
                    if (target != pt) p.FacingDirection = GetFacingDir(pt, target);
                    ExecuteOnTarget(target, _currentTargetKind ?? "");
                    _swingCountOnCurrent++;
                    _actionCooldownTicks = 20;

                    bool finishedThis = true;
                    if (_currentTargetKind == "trees")
                    {
                        var vec = new Vector2(target.X, target.Y);
                        bool stillTree = Game1.currentLocation.terrainFeatures.TryGetValue(vec, out var tf) && tf is Tree;
                        finishedThis = !stillTree || _swingCountOnCurrent >= 14;
                    }
                    if (finishedThis)
                    {
                        _doneCount++;
                        _remainingCount--;
                        _currentTargetTile = null;
                        _currentAnimalId = 0;
                        _swingCountOnCurrent = 0;
                        if (_remainingCount <= 0)
                        {
                            Game1.addHUDMessage(new HUDMessage($"桌灵干完啦！共完成 {_doneCount} 项", 2));
                            StopTask("completed");
                        }
                    }
                    return;
                }
                _currentTargetTile = null;
                _swingCountOnCurrent = 0;
            }

            var next = FindNearestTarget();
            if (next == null)
            {
                Game1.addHUDMessage(new HUDMessage($"周围没有可处理的目标了（已完成 {_doneCount} 项）", 2));
                StopTask("no_more_targets");
                return;
            }

            (Point targetTile, string kind, Point standTile, long animalId) = next.Value;
            _currentTargetTile = targetTile;
            _currentTargetKind = kind;
            _currentAnimalId = animalId;
            _swingCountOnCurrent = 0;
            _pathTimeoutTicks = 0;

            if (p.TilePoint != standTile)
                p.controller = new PathFindController(p, Game1.currentLocation, standTile, GetFacingDir(standTile, targetTile));
        }

        // ================= 跨地图 BFS 自动寻路 + 自动去皮埃尔买种子 =================
        private void TickCrossMapNavigation()
        {
            var p = Game1.player;
            var loc = Game1.currentLocation;
            if (p.controller != null)
            {
                _pathTimeoutTicks++;
                if (_pathTimeoutTicks > 240) { p.controller = null; _navRetryCount++; }
                return;
            }

            // 已经到达目标地图！
            if (loc.Name.Equals(_navDestMap, StringComparison.OrdinalIgnoreCase))
            {
                if (_activeTaskType == "goto")
                {
                    Game1.addHUDMessage(new HUDMessage($"已到达目的地: {_navDestMap}！", 2));
                    StopTask("arrived");
                    return;
                }
                if (_activeTaskType == "buy_seeds")
                {
                    Point counter = new(4, 19); // 皮埃尔杂货店柜台前
                    if (Vector2.Distance(new Vector2(p.TilePoint.X, p.TilePoint.Y), new Vector2(counter.X, counter.Y)) <= 2.5f)
                    {
                        CompleteSeedPurchase();
                        return;
                    }
                    if (!StepTowardPoint(counter))
                    {
                        CompleteSeedPurchase(); // 兜底：已在店内直接完成购买
                    }
                    return;
                }
            }

            // 还在路上：用 BFS 找通往目标地图的下一跳 Warp
            Warp? nextWarp = FindNextWarpTowards(loc.Name, _navDestMap);
            if (nextWarp == null)
            {
                Game1.addHUDMessage(new HUDMessage($"找不到通往 {_navDestMap} 的路线", 3));
                StopTask("no_route");
                return;
            }

            Point warpPt = new(nextWarp.X, nextWarp.Y);
            float dist = Vector2.Distance(new Vector2(p.TilePoint.X, p.TilePoint.Y), new Vector2(warpPt.X, warpPt.Y));
            if (dist <= 3.5f || _navRetryCount >= 3)
            {
                // 到达传送口附近，平滑切图进入下一张地图
                _navRetryCount = 0;
                _warpWaitTicks = 35;
                Game1.warpFarmer(nextWarp.TargetName, nextWarp.TargetX, nextWarp.TargetY, false);
                return;
            }

            if (!StepTowardPoint(warpPt))
            {
                _navRetryCount++;
            }
        }

        private bool StepTowardPoint(Point goal)
        {
            var p = Game1.player;
            var loc = Game1.currentLocation;
            Point pt = p.TilePoint;
            float dist = Vector2.Distance(new Vector2(pt.X, pt.Y), new Vector2(goal.X, goal.Y));

            // 如果距离超过 14 格，分段走中间路点，避免大地图 A* 超出节点上限
            Point stepGoal = goal;
            if (dist > 14f)
            {
                float ratio = 12f / dist;
                stepGoal = new Point(pt.X + (int)((goal.X - pt.X) * ratio), pt.Y + (int)((goal.Y - pt.Y) * ratio));
            }

            for (int r = 0; r <= 3; r++)
            {
                for (int dx = -r; dx <= r; dx++)
                {
                    for (int dy = -r; dy <= r; dy++)
                    {
                        Point cand = new(stepGoal.X + dx, stepGoal.Y + dy);
                        if (cand == pt) continue;
                        var ctrl = new PathFindController(p, loc, cand, GetFacingDir(pt, cand));
                        if (ctrl.pathToEndPoint != null && ctrl.pathToEndPoint.Count > 0)
                        {
                            p.controller = ctrl;
                            _pathTimeoutTicks = 0;
                            return true;
                        }
                    }
                }
            }
            return false;
        }

        private Warp? FindNextWarpTowards(string startMap, string destMap)
        {
            var visited = new HashSet<string>(StringComparer.OrdinalIgnoreCase) { startMap };
            var queue = new Queue<(string mapName, Warp firstWarp)>();
            var startLoc = Game1.getLocationFromName(startMap);
            if (startLoc == null) return null;

            foreach (var w in startLoc.warps)
            {
                if (string.IsNullOrEmpty(w.TargetName) || !visited.Add(w.TargetName)) continue;
                if (w.TargetName.Equals(destMap, StringComparison.OrdinalIgnoreCase)) return w;
                queue.Enqueue((w.TargetName, w));
            }

            while (queue.Count > 0)
            {
                var (curName, firstWarp) = queue.Dequeue();
                var curLoc = Game1.getLocationFromName(curName);
                if (curLoc == null) continue;
                foreach (var w in curLoc.warps)
                {
                    if (string.IsNullOrEmpty(w.TargetName) || !visited.Add(w.TargetName)) continue;
                    if (w.TargetName.Equals(destMap, StringComparison.OrdinalIgnoreCase)) return firstWarp;
                    queue.Enqueue((w.TargetName, firstWarp));
                }
            }
            return null;
        }

        private void CompleteSeedPurchase()
        {
            var (seedId, seedCn, unitPrice) = ResolveSeed(_buySeedName, Game1.currentSeason);
            int totalCost = unitPrice * _buySeedCount;
            if (Game1.player.Money < totalCost)
            {
                int affordable = Game1.player.Money / unitPrice;
                if (affordable <= 0)
                {
                    Game1.addHUDMessage(new HUDMessage($"金币不够买 {seedCn} 啦！", 3));
                    StopTask("insufficient_money");
                    return;
                }
                _buySeedCount = affordable;
                totalCost = unitPrice * _buySeedCount;
            }

            Game1.player.Money -= totalCost;
            var item = ItemRegistry.Create($"(O){seedId}", _buySeedCount);
            Game1.player.addItemToInventory(item);
            Game1.playSound("purchaseClick");
            Game1.addHUDMessage(new HUDMessage($"桌灵帮你买好啦！{_buySeedCount} 包{seedCn}（花费 {totalCost} 金）", 2));
            StopTask("purchased");
        }

        private static (string id, string cn, int price) ResolveSeed(string req, string season)
        {
            string r = (req ?? "").ToLower();
            if (r.Contains("土豆") || r.Contains("potato")) return ("475", "土豆种子", 50);
            if (r.Contains("菜花") || r.Contains("花椰菜") || r.Contains("cauliflower")) return ("474", "花椰菜种子", 80);
            if (r.Contains("防风草") || r.Contains("parsnip")) return ("472", "防风草种子", 20);
            if (r.Contains("甜瓜") || r.Contains("melon")) return ("479", "甜瓜种子", 80);
            if (r.Contains("蓝莓") || r.Contains("blueberry")) return ("481", "蓝莓种子", 80);
            if (r.Contains("南瓜") || r.Contains("pumpkin")) return ("490", "南瓜种子", 100);
            if (r.Contains("蔓越莓") || r.Contains("cranberr")) return ("493", "蔓越莓种子", 240);
            return season switch
            {
                "summer" => ("481", "蓝莓种子", 80),
                "fall" => ("490", "南瓜种子", 100),
                _ => ("472", "防风草种子", 20)
            };
        }

        private IEnumerable<FarmAnimal> GetLocationAnimals(GameLocation loc)
        {
            if (loc is Farm farm) return farm.animals.Values;
            if (loc is AnimalHouse ah) return ah.animals.Values;
            return Array.Empty<FarmAnimal>();
        }

        private (Point targetTile, string kind, Point standTile, long animalId)? FindNearestTarget()
        {
            var p = Game1.player;
            var loc = Game1.currentLocation;
            Point pt = p.TilePoint;
            var candidates = new List<(Point tile, string kind, float dist, long animalId)>();

            if (_activeTaskType == "water")
            {
                foreach (var pair in loc.terrainFeatures.Pairs)
                    if (pair.Value is HoeDirt d && d.crop != null && !d.crop.dead.Value && d.state.Value == HoeDirt.dry)
                    {
                        float dist = Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y));
                        if (dist <= 22f) candidates.Add((new Point((int)pair.Key.X, (int)pair.Key.Y), "water", dist, 0));
                    }
            }
            else if (_activeTaskType == "harvest")
            {
                foreach (var pair in loc.terrainFeatures.Pairs)
                    if (pair.Value is HoeDirt d && d.readyForHarvest())
                    {
                        float dist = Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y));
                        if (dist <= 22f) candidates.Add((new Point((int)pair.Key.X, (int)pair.Key.Y), "harvest", dist, 0));
                    }
            }
            else if (_activeTaskType == "plant")
            {
                foreach (var pair in loc.terrainFeatures.Pairs)
                    if (pair.Value is HoeDirt d && d.crop == null)
                    {
                        float dist = Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y));
                        if (dist <= 20f) candidates.Add((new Point((int)pair.Key.X, (int)pair.Key.Y), "plant", dist, 0));
                    }
            }
            else if (_activeTaskType == "hoe")
            {
                for (int dx = -6; dx <= 6; dx++)
                    for (int dy = -6; dy <= 6; dy++)
                    {
                        if (dx == 0 && dy == 0) continue;
                        int tx = pt.X + dx, ty = pt.Y + dy;
                        var vec = new Vector2(tx, ty);
                        if (loc.doesTileHaveProperty(tx, ty, "Diggable", "Back") != null
                            && !loc.Objects.ContainsKey(vec) && !loc.terrainFeatures.ContainsKey(vec))
                            candidates.Add((new Point(tx, ty), "hoe", Vector2.Distance(vec, new Vector2(pt.X, pt.Y)), 0));
                    }
            }
            else if (_activeTaskType == "pet")
            {
                foreach (var animal in GetLocationAnimals(loc))
                    if (!animal.wasPet.Value)
                    {
                        Point apt = animal.TilePoint;
                        float dist = Vector2.Distance(new Vector2(apt.X, apt.Y), new Vector2(pt.X, pt.Y));
                        if (dist <= 25f) candidates.Add((apt, "pet", dist, animal.myID.Value));
                    }
            }
            else
            {
                if (_activeTarget == "trees")
                {
                    foreach (var pair in loc.terrainFeatures.Pairs)
                        if (pair.Value is Tree tr && tr.growthStage.Value >= 5)
                        {
                            float dist = Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y));
                            if (dist <= 25f) candidates.Add((new Point((int)pair.Key.X, (int)pair.Key.Y), "trees", dist, 0));
                        }
                }
                else
                {
                    foreach (var pair in loc.Objects.Pairs)
                    {
                        float dist = Vector2.Distance(pair.Key, new Vector2(pt.X, pt.Y));
                        if (dist > 22f) continue;
                        var o = pair.Value;
                        string? kind = null;
                        if (o.Name.Contains("Weed", StringComparison.OrdinalIgnoreCase)) kind = "weeds";
                        else if (o.Name.Equals("Twig", StringComparison.OrdinalIgnoreCase)) kind = "twigs";
                        else if (o.Name.Equals("Stone", StringComparison.OrdinalIgnoreCase)) kind = "stones";
                        else if (o.IsSpawnedObject) kind = "forage";
                        if (kind != null && (_activeTarget == "all" || _activeTarget == kind))
                            candidates.Add((new Point((int)pair.Key.X, (int)pair.Key.Y), kind, dist, 0));
                    }
                }
            }

            foreach (var c in candidates.OrderBy(x => x.dist))
            {
                Point? stand = FindReachableAdjacent(c.tile);
                if (stand.HasValue) return (c.tile, c.kind, stand.Value, c.animalId);
            }
            return null;
        }

        private Point? FindReachableAdjacent(Point target)
        {
            var p = Game1.player;
            var loc = Game1.currentLocation;
            Point[] offsets = { new(0, 1), new(0, -1), new(1, 0), new(-1, 0) };
            foreach (var off in offsets.OrderBy(o => Math.Abs((target.X + o.X) - p.TilePoint.X) + Math.Abs((target.Y + o.Y) - p.TilePoint.Y)))
            {
                Point adj = new(target.X + off.X, target.Y + off.Y);
                if (adj == p.TilePoint) return adj;
                var test = new PathFindController(p, loc, adj, 2);
                if (test.pathToEndPoint != null && test.pathToEndPoint.Count > 0) return adj;
            }
            return null;
        }

        private void ExecuteOnTarget(Point target, string kind)
        {
            var p = Game1.player;
            var loc = Game1.currentLocation;

            if (kind is "forage" or "harvest") { loc.checkAction(new xTile.Dimensions.Location(target.X, target.Y), Game1.viewport, p); return; }
            if (kind == "pet")
            {
                var animal = GetLocationAnimals(loc).FirstOrDefault(a => a.myID.Value == _currentAnimalId);
                if (animal != null && !animal.wasPet.Value) animal.pet(p);
                return;
            }
            if (kind == "plant")
            {
                if (!SelectTool(i => i is SObject so && so.Category == SObject.SeedsCategory && so.Stack > 0))
                {
                    Game1.addHUDMessage(new HUDMessage("快捷栏里没有种子啦！", 3));
                    StopTask("no_seeds");
                    return;
                }
                if (p.ActiveObject is SObject seed && seed.placementAction(loc, target.X * 64 + 32, target.Y * 64 + 32, p))
                    p.reduceActiveItemByOne();
                return;
            }

            bool equipped = kind switch
            {
                "weeds" => SelectTool(i => i.Name.Contains("Scythe", StringComparison.OrdinalIgnoreCase)),
                "twigs" or "trees" => SelectTool(i => i is Axe),
                "stones" => SelectTool(i => i is Pickaxe),
                "water" => SelectTool(i => i is WateringCan),
                "hoe" => SelectTool(i => i is Hoe),
                _ => false
            };
            if (!equipped) { Game1.addHUDMessage(new HUDMessage($"快捷栏里没找到对应工具 ({kind})", 3)); return; }
            p.lastClick = new Vector2(target.X * 64 + 32, target.Y * 64 + 32);
            p.BeginUsingTool();
        }

        private bool SelectTool(Func<Item, bool> predicate)
        {
            var items = Game1.player.Items;
            for (int i = 0; i < Math.Min(items.Count, 12); i++)
                if (items[i] != null && predicate(items[i])) { Game1.player.CurrentToolIndex = i; return true; }
            return false;
        }

        private static int GetFacingDir(Point from, Point to)
        {
            int dx = to.X - from.X, dy = to.Y - from.Y;
            return Math.Abs(dx) >= Math.Abs(dy) ? (dx > 0 ? 1 : 3) : (dy > 0 ? 2 : 0);
        }
    }
}