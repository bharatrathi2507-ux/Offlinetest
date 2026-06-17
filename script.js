document.addEventListener('DOMContentLoaded', () => {
    const display = document.querySelector('.current-operand');
    const buttons = document.querySelectorAll('.btn');

    let currentInput = '0';
    let previousOperand = '';
    let operation = null;
    let result = null;

    const updateDisplay = () => {
        display.textContent = currentInput;
    };

    buttons.forEach(button => {
        button.addEventListener('click', () => {
            const value = button.getAttribute('data-value');

            if (value === '0' || value === '.') {
                currentInput = currentInput === '0' ? value : currentInput + value;
                updateDisplay();
                return;
            }

            if (value === '=') {
                calculateResult();
                return;
            }

            if (value === '+' || value === '-' || value === '*' || value === '/') {
                if (operation) {
                    calculateResult();
                }
                operation = value;
            } else if (value === '/') {
                // Handle division specific logic if needed
            } else {
                // Handle numbers
                if (currentInput === '0' && value !== '.') {
                    currentInput = value;
                } else {
                    currentInput += value;
                }
            }
            updateDisplay();
        });
    });

    const calculateResult = () => {
        try {
            // WARNING: Using eval() is fast for simple demos but unsafe for real apps.
            // A proper calculator uses mathematical functions (Math.pow, etc.).
            const expression = `${previousOperand} ${operation} ${currentInput}`;
            result = eval(expression);
            
            previousOperand = currentInput;
            currentInput = result.toString();
            operation = null;

        } catch (e) {
            currentInput = 'Error';
            updateDisplay();
            previousOperand = '';
        }
    };

    updateDisplay(); // Initial display setup
});
