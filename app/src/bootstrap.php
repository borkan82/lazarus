<?php

declare(strict_types=1);

/*
 * Wires the application by hand (constructor injection, no container) and
 * returns the HTTP kernel. The database connection opens on first use.
 */

use App\Config;
use App\Controller\HealthController;
use App\Controller\HomeController;
use App\Database;
use App\Http\Csrf;
use App\Http\Kernel;
use App\Http\NativeSession;
use App\Http\Router;
use App\Repository\ProjectRepository;
use App\Service\ProjectService;
use App\View;

require dirname(__DIR__) . '/vendor/autoload.php';

$config = Config::fromEnvironment(getenv());
$db = new Database($config);
$csrf = new Csrf(new NativeSession());
$view = new View(dirname(__DIR__) . '/templates');

$projects = new ProjectService(new ProjectRepository($db));

$home = new HomeController($view, $csrf, $projects);
$health = new HealthController($db);

$router = new Router();
$router->get('/', $home->index(...));
$router->post('/projects', $home->createProject(...));
$router->get('/health', $health->show(...));

return new Kernel($router, $csrf);
