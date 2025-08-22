import chess
import threading
import time
from flask import Flask
from flask import render_template_string, request
from flask_socketio import SocketIO

# ---------------------------
# Flask + SocketIO setup
# ---------------------------
app = Flask(__name__)
socketio = SocketIO(app)

# ---------------------------
# Game state
# ---------------------------
board = chess.Board()
move_history = []
game_running = [False]  # list for mutable reference

# ---------------------------
# Evaluation function
# ---------------------------
piece_values = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
    chess.KING: 20000
}

pawn_table = [
 0, 0, 0, 0, 0, 0, 0, 0,
 5,10,10,-20,-20,10,10,5,
 5,-5,-10,0,0,-10,-5,5,
 0,0,0,20,20,0,0,0,
 5,5,10,25,25,10,5,5,
10,10,20,30,30,20,10,10,
50,50,50,50,50,50,50,50,
0,0,0,0,0,0,0,0
]

def evaluate(board):
    score = 0
    for square in chess.SQUARES:
        piece = board.piece_at(square)
        if piece:
            value = piece_values[piece.piece_type]
            pst = 0
            if piece.piece_type == chess.PAWN:
                pst = pawn_table[square]
            score += value + pst if piece.color == chess.WHITE else -(value + pst)
    # Mobility
    score += 10 * (len(list(board.legal_moves)) if board.turn == chess.WHITE else -len(list(board.legal_moves)))
    # Predict opponent captures
    for move in board.legal_moves:
        if board.is_capture(move):
            captured = board.piece_at(move.to_square)
            if captured:
                score -= 0.5 * piece_values[captured.piece_type] if board.turn == chess.WHITE else 0.5 * piece_values[captured.piece_type]
    return score

# ---------------------------
# Minimax + alpha-beta
# ---------------------------
def minimax(board, depth, alpha, beta, is_maximizing):
    if depth == 0 or board.is_game_over():
        return evaluate(board), None
    best_move = None
    if is_maximizing:
        max_eval = -float('inf')
        for move in board.legal_moves:
            board.push(move)
            eval_score, _ = minimax(board, depth-1, alpha, beta, False)
            board.pop()
            if eval_score > max_eval:
                max_eval = eval_score
                best_move = move
            alpha = max(alpha, eval_score)
            if beta <= alpha:
                break
        return max_eval, best_move
    else:
        min_eval = float('inf')
        for move in board.legal_moves:
            board.push(move)
            eval_score, _ = minimax(board, depth-1, alpha, beta, True)
            board.pop()
            if eval_score < min_eval:
                min_eval = eval_score
                best_move = move
            beta = min(beta, eval_score)
            if beta <= alpha:
                break
        return min_eval, best_move

def get_best_move(board, depth=2):
    _, move = minimax(board, depth, -float('inf'), float('inf'), board.turn == chess.WHITE)
    return move

# ---------------------------
# Self-play loop
# ---------------------------
def self_play(depth=2, sleep_time=0.5):
    global board, move_history, game_running
    board.reset()
    move_history = []
    game_running[0] = True
    while not board.is_game_over() and game_running[0]:
        move = get_best_move(board, depth)
        board.push(move)
        move_history.append(move.uci())
        socketio.emit('board_update', {
            'fen': board.fen(),
            'history': move_history,
            'turn': 'White' if board.turn == chess.WHITE else 'Black'
        })
        socketio.sleep(sleep_time)
    game_running[0] = False
    socketio.emit('game_over', {'result': board.result(), 'history': move_history})

# ---------------------------
# Flask routes
# ---------------------------
@app.route('/')
def index():
    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head>
    <meta charset="UTF-8">
    <title>UziBot Dashboard</title>
    <style>
    body { background:#2b2b2b; color:#e0e0e0; font-family:Arial,sans-serif; margin:0; padding:0; }
    .container { max-width:900px; margin:20px auto; padding:20px; }
    header { text-align:center; margin-bottom:20px; }
    header h1 { color:#8b5cf6; margin:0; }
    header p { color:#b0b0b0; }
    .menu { display:flex; justify-content:space-around; margin-bottom:20px; }
    .menu button { background:#3a3a3a; color:#e0e0e0; border:none; padding:10px 20px; font-size:16px; cursor:pointer; border-radius:5px; transition:0.2s; }
    .menu button:hover { background:#8b5cf6; color:#fff; }
    .board-container { display:flex; justify-content:center; margin-bottom:20px; }
    .status, .turn, .history { text-align:center; font-size:16px; color:#b0b0b0; margin:5px 0; }
    </style>
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/chessboardjs@1.0.0/dist/chessboard.min.css">
    </head>
    <body>
    <div class="container">
        <header>
            <h1>UziBot</h1>
            <p>Chess Bot Dashboard</p>
        </header>
        <div class="menu">
            <button onclick="startSelfPlay()">Self-Play Training</button>
            <button onclick="stopGame()">Stop Game</button>
        </div>
        <div class="board-container">
            <div id="board" style="width:480px"></div>
        </div>
        <div class="status" id="status">Status: Idle</div>
        <div class="turn" id="turn">Turn: White</div>
        <div class="history" id="history">Move History:</div>
        <label for="speed">Speed:</label>
        <input type="range" id="speed" min="0.1" max="2" step="0.1" value="0.5" onchange="updateSpeed(this.value)">
    </div>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/socket.io/4.7.2/socket.io.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/chessboardjs@1.0.0/dist/chessboard.min.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/chess.js/1.0.0/chess.min.js"></script>
    <script>
    var board = Chessboard('board', 'start');
    var socket = io();
    var speed = 0.5;

    socket.on('board_update', function(data){
        board.position(data.fen);
        document.getElementById('turn').innerText = "Turn: " + data.turn;
        document.getElementById('history').innerText = "Move History: " + data.history.join(', ');
        document.getElementById('status').innerText = "Status: Running";
    });

    socket.on('game_over', function(data){
        document.getElementById('status').innerText = "Game Over: " + data.result;
    });

    function startSelfPlay(){
        fetch('/start_self_play', {method:'POST'});
    }

    function stopGame(){
        fetch('/stop_game', {method:'POST'});
    }

    function updateSpeed(value){
        speed = parseFloat(value);
    }
    </script>
    </body>
    </html>
    """
    return render_template_string(html)

@app.route('/start_self_play', methods=['POST'])
def start_self_play_route():
    if not game_running[0]:
        thread = threading.Thread(target=self_play, args=(2, 0.5, socketio))
        thread.start()
    return {'status': 'started'}

@app.route('/stop_game', methods=['POST'])
def stop_game_route():
    game_running[0] = False
    return {'status': 'stopped'}

# ---------------------------
# Run server
# ---------------------------
if __name__ == "__main__":
    socketio.run(app, debug=True)
