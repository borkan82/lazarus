<?php

declare(strict_types=1);

namespace App\Controller;

use App\Http\Csrf;
use App\Http\Request;
use App\Http\Response;
use App\Service\ProjectService;
use App\Service\ValidationError;
use App\View;

final readonly class HomeController
{
    public function __construct(
        private View $view,
        private Csrf $csrf,
        private ProjectService $projects,
    ) {
    }

    /** @param array<string, string> $params */
    public function index(Request $request, array $params): Response
    {
        return $this->page();
    }

    /** @param array<string, string> $params */
    public function createProject(Request $request, array $params): Response
    {
        $name = $request->input('name') ?? '';
        try {
            $this->projects->create($name);
        } catch (ValidationError $error) {
            return $this->page($error->getMessage(), $name, 422);
        }

        return Response::redirect('/');
    }

    private function page(?string $error = null, string $name = '', int $status = 200): Response
    {
        return Response::html($this->view->render('home', [
            'title' => 'Projects',
            'projects' => $this->projects->all(),
            'csrf' => $this->csrf->token(),
            'error' => $error,
            'name' => $name,
        ]), $status);
    }
}
