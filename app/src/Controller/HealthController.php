<?php

declare(strict_types=1);

namespace App\Controller;

use App\Database;
use App\Http\Request;
use App\Http\Response;
use Throwable;

final readonly class HealthController
{
    public function __construct(private Database $db)
    {
    }

    /** @param array<string, string> $params */
    public function show(Request $request, array $params): Response
    {
        try {
            $this->db->pdo()->query('SELECT 1');
            $database = 'ok';
        } catch (Throwable) {
            $database = 'unreachable';
        }
        $ok = $database === 'ok';

        return Response::json(['status' => $ok ? 'ok' : 'degraded', 'database' => $database], $ok ? 200 : 503);
    }
}
