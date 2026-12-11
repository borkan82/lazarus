<?php

declare(strict_types=1);

/*
 * Builds the real dependencies and returns the HTTP kernel (see
 * App\Application). The database and Redis connect on first use.
 */

use App\Application;
use App\Config;
use App\Database;
use App\Http\NativeSession;
use App\Service\HttpEngineClient;
use App\Service\RedisJobQueue;
use Predis\Client;

require dirname(__DIR__) . '/vendor/autoload.php';

$config = Config::fromEnvironment(getenv());
$redis = new Client(
    ['host' => $config->redisHost, 'port' => $config->redisPort, 'timeout' => 2.0, 'read_write_timeout' => 2.0],
);

return Application::kernel(
    new Database($config),
    new NativeSession(),
    new HttpEngineClient($config->engineApiUrl),
    new RedisJobQueue($redis),
);
